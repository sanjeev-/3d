#!/usr/bin/env python3
"""
Image-to-GLB via TRELLIS.2 on Modal cloud GPUs.

Takes a single image path or a directory of images and produces .glb 3D models
using Microsoft's TRELLIS.2-4B image-to-3D pipeline running on Modal GPUs.

Usage (from the py310-3d virtualenv):
    # Single image
    py310-3d/bin/python scripts/utils/image_to_glb_trellis2.py \
        --input path/to/image.png --output renders/glb/

    # Directory of images (processes *.png, *.jpg, *.jpeg, *.webp, *.bmp, *.tif)
    py310-3d/bin/python scripts/utils/image_to_glb_trellis2.py \
        --input path/to/images/ --output renders/glb/

    # Generate the image from a text prompt first (OpenAI gpt-image-2),
    # forcing a white background, then run it through TRELLIS:
    py310-3d/bin/python scripts/utils/image_to_glb_trellis2.py \
        --prompt "a vintage red telephone" --output renders/glb/

Prereqs (one-time):
    py310-3d/bin/modal token new
    # For --prompt mode: export OPENAI_API_KEY=... (lives in ~/.bashrc)

Notes:
    - TRELLIS.2 requires CUDA 12.4 + PyTorch 2.6.0 and several compiled
      extensions (flash-attn, nvdiffrast, nvdiffrec, cumesh, o-voxel,
      flexgemm). The Modal image below mirrors upstream's setup.sh.
    - Needs an NVIDIA GPU with >=24 GB memory. Default is A100-80GB.
    - The first run will download the 4 B-param checkpoint (~16 GB) into the
      `trellis2-hf-cache` Modal Volume; subsequent runs are warm.
    - Model card: https://huggingface.co/microsoft/TRELLIS.2-4B
    - Source:     https://github.com/microsoft/TRELLIS.2
"""

import argparse
import os
import re
import shutil
import sys
import time
from pathlib import Path
from typing import List

import modal


# --- Text-to-image prompt mode -------------------------------------------------

DEFAULT_IMAGE_MODEL = "gpt-image-2"
DEFAULT_IMAGE_SIZE = "1024x1024"


def _slugify(text: str, max_len: int = 60) -> str:
    """Filesystem-safe slug from a free-form prompt."""
    s = re.sub(r"[^a-z0-9]+", "_", text.lower()).strip("_")
    return s[:max_len] or "prompt"


def _generate_image_from_prompt(
    prompt: str,
    output_path: Path,
    model: str = DEFAULT_IMAGE_MODEL,
    size: str = DEFAULT_IMAGE_SIZE,
) -> Path:
    """Generate an image from ``prompt`` via OpenAI's Images API and save it.

    The prompt is wrapped to force an isolated subject on a pure white
    background — that's what TRELLIS.2's segmentation likes best.
    """
    import base64

    try:
        from openai import OpenAI
    except ImportError as e:
        raise SystemExit(
            "openai package required for --prompt mode. "
            "Install with: py310-3d/bin/pip install openai"
        ) from e

    api_key = os.environ.get("OPENAI_API_KEY")
    if not api_key:
        raise SystemExit(
            "OPENAI_API_KEY not set. `source ~/.bashrc` before running, "
            "or export it in this shell."
        )

    full_prompt = (
        f"{prompt}. The subject is isolated on a pure solid white "
        "(#FFFFFF) background, centered, the full subject visible with "
        "no cropping, soft even studio lighting, no shadows on the "
        "background, no text, no watermarks, no border."
    )

    client = OpenAI(api_key=api_key)
    print(f"Generating image via {model}: {prompt!r}")
    resp = client.images.generate(
        model=model,
        prompt=full_prompt,
        size=size,
        n=1,
    )

    b64 = resp.data[0].b64_json
    if b64 is None:
        # Some models return a URL instead of inline base64; fetch it.
        import urllib.request

        url = resp.data[0].url
        if not url:
            raise RuntimeError("OpenAI image response had neither b64_json nor url")
        image_bytes = urllib.request.urlopen(url).read()
    else:
        image_bytes = base64.b64decode(b64)

    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_bytes(image_bytes)
    print(f"  wrote {output_path} ({len(image_bytes) / 1024:.0f} KB)")
    return output_path


# --- Modal app & shared volumes -------------------------------------------------

app = modal.App("trellis2-image-to-glb")

# Persist the HuggingFace cache so the 4 B-param checkpoint is downloaded once.
hf_cache_volume = modal.Volume.from_name("trellis2-hf-cache", create_if_missing=True)
HF_CACHE_PATH = "/cache/huggingface"

# Output volume — generate() writes the GLB here and the local launcher streams
# it back. Avoids Modal SDK 1.2.6's broken BlobGet path for >32 MB return values.
outputs_volume = modal.Volume.from_name("trellis2-outputs", create_if_missing=True)
OUTPUTS_PATH = "/outputs"

# Default Modal GPU. TRELLIS.2 needs >=24 GB VRAM; A100-80GB is comfortable and
# H100 is fastest. Override at the CLI with --gpu.
DEFAULT_GPU = "A100-80GB"

# Supported input extensions when the user passes a directory.
SUPPORTED_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tif", ".tiff"}


# --- Container image ------------------------------------------------------------
# TRELLIS.2's setup.sh expects CUDA 12.4 + PyTorch 2.6.0 and builds several
# C/CUDA extensions during install, so we need the `devel` CUDA base image
# (not `runtime`) and a matching torch wheel. The TORCH_CUDA_ARCH_LIST entries
# cover Ampere (8.0/8.6), Ada (8.9) and Hopper (9.0).

trellis2_image = (
    modal.Image.from_registry(
        "nvidia/cuda:12.4.1-cudnn-devel-ubuntu22.04",
        add_python="3.10",
    )
    .apt_install(
        "git",
        "wget",
        "cmake",
        "build-essential",
        # Modal's add_python="3.10" Python sysconfig is built with clang, so
        # torch's BuildExtension uses clang++ for the final link step. Without
        # this, CUDA extensions compile but fail to link.
        "clang",
        "ninja-build",
        "ffmpeg",
        # GL / OpenCV runtime libs needed by nvdiffrast / opencv-python
        "libgl1",
        "libglib2.0-0",
        "libsm6",
        "libxext6",
        "libxrender1",
        "libxxf86vm1",
        "libxfixes3",
        "libegl1",
        # pillow-simd compiles against jpeg/png/zlib dev headers.
        "libjpeg-dev",
        "libpng-dev",
        "zlib1g-dev",
    )
    .env(
        {
            # OpenEXR support for the HDRI envmap loader used by TRELLIS.2.
            "OPENCV_IO_ENABLE_OPENEXR": "1",
            "PYTORCH_CUDA_ALLOC_CONF": "expandable_segments:True",
            # `flash-attn` is what setup.sh installs; switch to `xformers` for
            # pre-Ampere GPUs.
            "ATTN_BACKEND": "flash-attn",
            "SPCONV_ALGO": "native",
            "PYTHONUNBUFFERED": "1",
            "HF_HOME": HF_CACHE_PATH,
            # Use the fast Rust-based HF downloader for the 16 GB checkpoint.
            "HF_HUB_ENABLE_HF_TRANSFER": "1",
            # Build extensions for all common datacenter GPUs.
            "TORCH_CUDA_ARCH_LIST": "8.0;8.6;8.9;9.0",
        }
    )
    .pip_install(
        "torch==2.6.0",
        "torchvision==0.21.0",
        index_url="https://download.pytorch.org/whl/cu124",
    )
    .pip_install(
        "huggingface_hub[hf_transfer]",
        "imageio[ffmpeg]",
        "opencv-python-headless",
        "trimesh",
        "numpy",
        # Build deps needed by every --no-build-isolation install below.
        "setuptools",
        "wheel",
        "ninja",
        "packaging",
    )
    # `setup.sh` is the upstream installer but it (a) shells out to `sudo apt`,
    # (b) pip-installs flash-attn without `--no-build-isolation`, and (c) does
    # an `nvidia-smi` precheck at build time. Rather than patch it, replicate
    # its install steps directly with Modal-friendly flags.
    .pip_install(
        # Basic deps mirroring setup.sh's `--basic` block.
        "imageio",
        "imageio-ffmpeg",
        "tqdm",
        "easydict",
        "ninja",
        # transformers 5.x renamed DINOv3ViTModel's `.layer` attribute (moved
        # under `.encoder`), but TRELLIS.2's image_feature_extractor still
        # iterates `self.model.layer` directly. Pin to the 4.x series.
        "transformers>=4.51,<5",
        "gradio==6.0.1",
        "tensorboard",
        "pandas",
        "lpips",
        "zstandard",
        "kornia",
        "timm",
        # setup.sh installs `pillow-simd` for SIMD-accelerated PIL ops, but it
        # only builds with clang (not in the gcc-based CUDA image). Stock
        # Pillow comes in transitively via imageio/gradio and is a drop-in.
        "utils3d @ git+https://github.com/EasternJournalist/utils3d.git@9a4eb15e4021b67b12c460c7057d642626897ec8",
    )
    .run_commands(
        # Clone TRELLIS.2 + all submodules (o-voxel is one of them).
        "git clone -b main --recursive https://github.com/microsoft/TRELLIS.2.git /opt/TRELLIS.2",
        # flash-attn's PyPI sdist requires a 30+ min compile. Use the prebuilt
        # wheel from the upstream GitHub releases matching torch 2.6 + CUDA 12
        # + Python 3.10 + Linux x86_64 (cxx11abiFALSE = default torch ABI).
        "pip install https://github.com/Dao-AILab/flash-attention/releases/download/"
        "v2.7.3/flash_attn-2.7.3+cu12torch2.6cxx11abiFALSE-cp310-cp310-linux_x86_64.whl",
        # nvdiffrast / nvdiffrec — compiled CUDA extensions; mirror setup.sh.
        "git clone -b v0.4.0 https://github.com/NVlabs/nvdiffrast.git /tmp/extensions/nvdiffrast && "
        "pip install /tmp/extensions/nvdiffrast --no-build-isolation",
        "git clone -b renderutils https://github.com/JeffreyXiang/nvdiffrec.git /tmp/extensions/nvdiffrec && "
        "pip install /tmp/extensions/nvdiffrec --no-build-isolation",
        # CuMesh / FlexGEMM live in their own repos; o-voxel is a submodule.
        "git clone --recursive https://github.com/JeffreyXiang/CuMesh.git /tmp/extensions/CuMesh && "
        "pip install /tmp/extensions/CuMesh --no-build-isolation",
        "git clone --recursive https://github.com/JeffreyXiang/FlexGEMM.git /tmp/extensions/FlexGEMM && "
        "pip install /tmp/extensions/FlexGEMM --no-build-isolation",
        "pip install /opt/TRELLIS.2/o-voxel --no-build-isolation",
    )
    .workdir("/opt/TRELLIS.2")
)


# --- Modal class: load pipeline once per container -----------------------------


@app.cls(
    image=trellis2_image,
    gpu=DEFAULT_GPU,
    timeout=60 * 60,  # 1 hour — checkpoint cold-load + inference fits easily
    volumes={HF_CACHE_PATH: hf_cache_volume, OUTPUTS_PATH: outputs_volume},
    # TRELLIS.2 pulls the gated `facebook/dinov3-vitl16-pretrain-lvd1689m`
    # encoder at load time; without HF_TOKEN the download 401s.
    secrets=[modal.Secret.from_name("huggingface-secret")],
)
class Trellis2Runner:
    """A long-lived container that loads the TRELLIS.2 pipeline once and then
    services many `generate` calls. Use `.generate.starmap(...)` from the
    local launcher to fan out across containers in parallel."""

    @modal.enter()
    def setup(self):
        import os

        os.environ.setdefault("OPENCV_IO_ENABLE_OPENEXR", "1")

        from trellis2.pipelines import Trellis2ImageTo3DPipeline

        print("Loading TRELLIS.2-4B pipeline …")
        t0 = time.time()
        self.pipeline = Trellis2ImageTo3DPipeline.from_pretrained(
            "microsoft/TRELLIS.2-4B"
        )
        self.pipeline.cuda()
        print(f"Pipeline ready in {time.time() - t0:.1f}s")

    @modal.method()
    def generate(self, image_bytes: bytes, name: str) -> dict:
        """Run image-to-3D on a single image and persist the GLB to the
        outputs volume.

        Args:
            image_bytes: Raw bytes of the input image (PNG/JPEG/WEBP/…).
            name: Original filename (used for logging + output naming).

        Returns:
            Dict with ``success``, ``name``, ``output_filename`` (path in the
            outputs volume), ``size_bytes``, ``error``, ``duration_seconds``.
        """
        import io
        import traceback
        from pathlib import Path as P

        from PIL import Image
        import o_voxel

        result = {
            "name": name,
            "success": False,
            "output_filename": None,
            "size_bytes": None,
            "error": None,
            "duration_seconds": None,
        }

        started = time.time()
        try:
            # TRELLIS.2 handles background removal internally, but RGBA inputs
            # let callers pass pre-segmented assets if they want to.
            image = Image.open(io.BytesIO(image_bytes)).convert("RGBA")
            print(f"[{name}] image {image.size} -> running pipeline")
            mesh = self.pipeline.run(image)[0]
            mesh.simplify(16_777_216)

            # `to_glb` decimates the dense mesh, remeshes, and packs PBR
            # textures into the GLB. Parameters mirror the README example.
            glb = o_voxel.postprocess.to_glb(
                vertices=mesh.vertices,
                faces=mesh.faces,
                attr_volume=mesh.attrs,
                coords=mesh.coords,
                attr_layout=mesh.layout,
                voxel_size=mesh.voxel_size,
                aabb=[[-0.5, -0.5, -0.5], [0.5, 0.5, 0.5]],
                decimation_target=1_000_000,
                texture_size=4096,
                remesh=True,
                remesh_band=1,
                remesh_project=0,
                verbose=True,
            )

            out_filename = f"{P(name).stem}.glb"
            out_path = P(OUTPUTS_PATH) / out_filename
            # `extension_webp=True` packs textures as WebP for ~5x smaller GLBs.
            glb.export(str(out_path), extension_webp=True)
            size_bytes = out_path.stat().st_size
            # Make the file visible to the local launcher.
            outputs_volume.commit()
            result["output_filename"] = out_filename
            result["size_bytes"] = size_bytes
            result["success"] = True
            print(f"[{name}] ok ({size_bytes / 1024 / 1024:.1f} MB)")
        except Exception as e:  # noqa: BLE001 — surface any failure to caller
            result["error"] = f"{e}\n{traceback.format_exc()}"
            print(f"[{name}] FAILED: {e}")
        finally:
            result["duration_seconds"] = time.time() - started

        return result


# --- Local launcher -------------------------------------------------------------


def _collect_images(input_path: Path) -> List[Path]:
    """Resolve ``input_path`` to a sorted list of image files."""
    if input_path.is_file():
        if input_path.suffix.lower() not in SUPPORTED_EXTS:
            raise ValueError(
                f"Unsupported extension {input_path.suffix!r}; "
                f"expected one of {sorted(SUPPORTED_EXTS)}"
            )
        return [input_path]
    if input_path.is_dir():
        return sorted(
            p
            for p in input_path.iterdir()
            if p.is_file() and p.suffix.lower() in SUPPORTED_EXTS
        )
    raise FileNotFoundError(f"No such file or directory: {input_path}")


def _parse_args(argv=None):
    p = argparse.ArgumentParser(
        description="Convert images to GLB 3D models with TRELLIS.2 on Modal.",
    )
    src = p.add_mutually_exclusive_group(required=True)
    src.add_argument(
        "--input",
        "-i",
        type=Path,
        help="Path to a single image, or a directory containing images.",
    )
    src.add_argument(
        "--prompt",
        "-p",
        type=str,
        help=(
            "Generate the input image from this text prompt using OpenAI "
            "(default model gpt-image-2), forcing a white background, "
            "then feed it through TRELLIS.2. Requires OPENAI_API_KEY."
        ),
    )
    p.add_argument(
        "--output",
        "-o",
        required=True,
        type=Path,
        help="Local directory to write the generated .glb files into.",
    )
    p.add_argument(
        "--image-model",
        default=DEFAULT_IMAGE_MODEL,
        help=f"OpenAI image model for --prompt mode (default {DEFAULT_IMAGE_MODEL}).",
    )
    p.add_argument(
        "--image-size",
        default=DEFAULT_IMAGE_SIZE,
        help=f"Image size for --prompt mode (default {DEFAULT_IMAGE_SIZE}).",
    )
    p.add_argument(
        "--gpu",
        default=DEFAULT_GPU,
        help=(
            f"Modal GPU type (default {DEFAULT_GPU}; needs >=24 GB). "
            "Examples: A100-80GB, A100, H100."
        ),
    )
    return p.parse_args(argv)


def main(argv=None):
    args = _parse_args(argv)

    output_dir: Path = args.output.expanduser().resolve()

    if args.prompt:
        # Save generated images next to (but separate from) the GLB outputs
        # so the user can inspect what TRELLIS was actually fed.
        gen_dir = output_dir / "_generated_inputs"
        image_path = gen_dir / f"{_slugify(args.prompt)}.png"
        _generate_image_from_prompt(
            args.prompt,
            image_path,
            model=args.image_model,
            size=args.image_size,
        )
        input_path = image_path
    else:
        input_path = args.input.expanduser().resolve()

    images = _collect_images(input_path)
    if not images:
        print(f"No supported images found in {input_path}")
        sys.exit(1)

    output_dir.mkdir(parents=True, exist_ok=True)

    # Read each input image into memory; they ship inline in the task tuple.
    # Typical hero images are <10 MB, well within Modal's payload limits.
    tasks = [(img.read_bytes(), img.name) for img in images]
    # Used to copy each source image next to its GLB once the render lands.
    sources_by_name = {img.name: img for img in images}

    print(f"Submitting {len(images)} image(s) to Modal ({args.gpu})")
    for img in images:
        print(f"  - {img}")
    started = time.time()

    # Allow swapping the GPU class without editing the source.
    runner_cls = Trellis2Runner
    if args.gpu != DEFAULT_GPU:
        runner_cls = Trellis2Runner.with_options(gpu=args.gpu)

    successes, failures = 0, 0
    # Stream image-build + container logs to stdout so failures are debuggable.
    with modal.enable_output(), app.run():
        runner = runner_cls()
        for result in runner.generate.starmap(tasks):
            name = result["name"]
            if result["success"]:
                # The container called outputs_volume.commit(); reads from the
                # local Volume handle see the latest state without an explicit
                # reload (reload() is container-only).
                out_file = output_dir / result["output_filename"]
                with out_file.open("wb") as f:
                    for chunk in outputs_volume.read_file(
                        result["output_filename"]
                    ):
                        f.write(chunk)
                size_mb = result["size_bytes"] / (1024 * 1024)
                print(
                    f"  saved {out_file.name} ({size_mb:.1f} MB) "
                    f"in {result['duration_seconds']:.1f}s"
                )
                # Keep the image that produced this mesh right beside it, so a
                # GLB is never orphaned from the input it was generated from.
                src_img = sources_by_name.get(name)
                if src_img is not None:
                    src_copy = output_dir / (
                        f"{out_file.stem}_source_image{src_img.suffix.lower()}"
                    )
                    if src_copy.resolve() != src_img.resolve():
                        shutil.copy2(src_img, src_copy)
                    print(f"  saved {src_copy.name}")
                successes += 1
            else:
                print(f"  FAILED {name}: {result['error']}")
                failures += 1

    elapsed = time.time() - started
    print()
    print(f"Done in {elapsed:.1f}s — {successes} succeeded, {failures} failed")
    print(f"Output: {output_dir}")
    if failures:
        sys.exit(2)


if __name__ == "__main__":
    main()
