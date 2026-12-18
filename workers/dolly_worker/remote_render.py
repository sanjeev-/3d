"""Send a render to the GPU function, so agent jobs can run on a CPU (thinking and bpy edits need no GPU)."""
from __future__ import annotations

from pathlib import Path


def make_remote_renderer(store, inputs: dict, target: str, app: str = "dolly-workers", fn: str = "render_png"):
    """Upload the current working copy as a blob and render it, with the rest of the job's inputs, on the GPU."""
    import modal
    render = modal.Function.from_name(app, fn)

    def renderer(blend: Path, view: str, engine: str, size, frame=None, camera=None) -> bytes:
        h, _ = store.put_file(blend)
        files = dict(inputs, **{target: h})
        png_hash = render.remote(target=target, inputs=files, view=view, engine=engine, width=size[0], height=size[1],
                                 frame=frame, camera=camera)
        return store.get_bytes(png_hash)

    return renderer
