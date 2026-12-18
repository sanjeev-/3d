"""Video motion capture, independent of Blender and of the destination rig.

Single performer, constant-frame-rate input. Pose world coordinates are estimated
metres relative to the hips, NOT scene-space root motion. Missing detections stay
missing. Face scores use MediaPipe names and are not calibrated rig weights.
"""
from contextlib import ExitStack
import hashlib
import json
import math
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field, model_validator


class CaptureModel(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class Landmark(CaptureModel):
    x: float
    y: float
    z: float
    visibility: float = Field(default=1, ge=0, le=1)
    presence: float = Field(default=1, ge=0, le=1)


class CaptureFrame(CaptureModel):
    time: float = Field(ge=0)
    pose: list[Landmark] = Field(default_factory=list)
    world_pose: list[Landmark] = Field(default_factory=list)
    face: dict[str, float] = Field(default_factory=dict)

    @model_validator(mode="after")
    def valid_frame(self):
        if len(self.pose) not in (0, 33) or len(self.world_pose) != len(self.pose):
            raise ValueError("Pose requires matching sets of 33 image/world landmarks")
        if any(not math.isfinite(v) or not 0 <= v <= 1 for v in self.face.values()):
            raise ValueError("Face scores must be finite values in [0, 1]")
        return self


class MotionCaptureClip(CaptureModel):
    schema_version: int = Field(default=1, ge=1, le=1)
    source: str
    fps: float = Field(gt=0, le=1000)
    backend: str = "mediapipe"
    metadata: dict = Field(default_factory=dict)
    frames: list[CaptureFrame]

    @model_validator(mode="after")
    def ordered(self):
        if any(b.time <= a.time for a, b in zip(self.frames, self.frames[1:])):
            raise ValueError("Frame timestamps must be strictly increasing")
        return self

    def save(self, path):
        Path(path).write_text(self.model_dump_json(indent=2))

    @classmethod
    def load(cls, path):
        return cls.model_validate_json(Path(path).read_text())

    def report(self, threshold=0.5):
        if not 0 <= threshold <= 1:
            raise ValueError("threshold must be in [0, 1]")
        count = len(self.frames)
        visible = [sum(min(p.visibility, p.presence) >= threshold for p in f.pose)
                   for f in self.frames]
        return {"frames": count, "pose_frames": sum(bool(f.pose) for f in self.frames),
                "face_frames": sum(bool(f.face) for f in self.frames),
                "mean_confident_body_landmarks": sum(visible) / max(count, 1),
                "confidence_threshold": threshold,
                "duration_seconds": self.metadata.get("decoded_duration_seconds",
                    self.frames[-1].time + 1 / self.fps if count else 0),
                "warning": "Detection coverage is not tracking accuracy. Inspect the overlay."}


def capture_video(video, *, pose_model, face_model=None, stride=1, max_frames=None,
                  overlay=None):
    """Extract raw motion and optionally write a silent landmark-overlay MP4.

    Dependencies are loaded only here. Models must be explicitly supplied; this
    function does not download assets or send video to a service.
    """
    if not isinstance(stride, int) or stride < 1:
        raise ValueError("stride must be a positive integer")
    if max_frames is not None and (not isinstance(max_frames, int) or max_frames < 1):
        raise ValueError("max_frames must be a positive integer")
    for path in [video, pose_model] + ([face_model] if face_model else []):
        if not Path(path).is_file():
            raise FileNotFoundError(path)
    if overlay and Path(overlay).resolve() == Path(video).resolve():
        raise ValueError("overlay must not overwrite the source video")
    import cv2
    import mediapipe as mp
    from mediapipe.tasks.python import BaseOptions
    from mediapipe.tasks.python import vision

    def points(values):
        return [Landmark(x=p.x, y=p.y, z=p.z,
                         visibility=p.visibility if p.visibility is not None else 1,
                         presence=p.presence if p.presence is not None else 1) for p in values]

    frames = []
    with ExitStack() as stack:
        cap = cv2.VideoCapture(str(video))
        stack.callback(cap.release)
        if not cap.isOpened():
            raise ValueError(f"Cannot decode {video}")
        fps = cap.get(cv2.CAP_PROP_FPS)
        if not math.isfinite(fps) or not 0 < fps <= 1000:
            raise ValueError(f"Invalid source frame rate: {fps}")
        pose = stack.enter_context(vision.PoseLandmarker.create_from_options(
            vision.PoseLandmarkerOptions(base_options=BaseOptions(model_asset_path=str(pose_model)),
                                         running_mode=vision.RunningMode.VIDEO, num_poses=1)))
        face = None
        if face_model:
            face = stack.enter_context(vision.FaceLandmarker.create_from_options(
                vision.FaceLandmarkerOptions(base_options=BaseOptions(model_asset_path=str(face_model)),
                    running_mode=vision.RunningMode.VIDEO, num_faces=1,
                    output_face_blendshapes=True)))
        writer = None
        index = 0
        while max_frames is None or len(frames) < max_frames:
            ok, bgr = cap.read()
            if not ok:
                break
            current = index
            index += 1
            if current % stride:
                continue
            timestamp = round(current / fps * 1000)
            image = mp.Image(image_format=mp.ImageFormat.SRGB,
                             data=cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB))
            result = pose.detect_for_video(image, timestamp)
            facial = face.detect_for_video(image, timestamp) if face else None
            sample = CaptureFrame(time=current / fps,
                pose=points(result.pose_landmarks[0]) if result.pose_landmarks else [],
                world_pose=points(result.pose_world_landmarks[0]) if result.pose_world_landmarks else [],
                face={c.category_name: c.score for c in facial.face_blendshapes[0]}
                     if facial and facial.face_blendshapes else {})
            frames.append(sample)
            if overlay:
                h, w = bgr.shape[:2]
                if writer is None:
                    writer = cv2.VideoWriter(str(overlay), cv2.VideoWriter_fourcc(*"mp4v"),
                                             fps / stride, (w, h))
                    stack.callback(writer.release)
                    if not writer.isOpened():
                        raise RuntimeError(f"Cannot write overlay: {overlay}")
                for p in sample.pose:
                    if min(p.visibility, p.presence) >= .5:
                        cv2.circle(bgr, (round(p.x*w), round(p.y*h)), 5, (0, 255, 0), -1)
                if facial and facial.face_landmarks:
                    for p in facial.face_landmarks[0]:
                        cv2.circle(bgr, (round(p.x*w), round(p.y*h)), 1, (255, 200, 0), -1)
                cv2.putText(bgr, f"{sample.time:.2f}s pose={bool(sample.pose)} face={bool(sample.face)}",
                            (24, 36), cv2.FONT_HERSHEY_SIMPLEX, .7, (0, 255, 255), 2)
                writer.write(bgr)
    if not frames:
        raise ValueError("Video contains no decodable frames")
    return MotionCaptureClip(source=str(Path(video).resolve()), fps=fps/stride, frames=frames,
        metadata={"source_fps": fps, "stride": stride, "decoded_duration_seconds": index/fps,
                  "mediapipe_version": mp.__version__,
                  "coordinates": "image normalized; world hip-relative metres, x right/y down/z depth",
                  "model_sha256": {name: hashlib.sha256(Path(path).read_bytes()).hexdigest()
                      for name, path in [("pose", pose_model), ("face", face_model)] if path}})


def main():
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("video")
    parser.add_argument("output")
    parser.add_argument("--pose-model", required=True)
    parser.add_argument("--face-model")
    parser.add_argument("--overlay")
    parser.add_argument("--stride", type=int, default=1)
    parser.add_argument("--max-frames", type=int)
    args = vars(parser.parse_args())
    output = args.pop("output")
    if Path(output).resolve() == Path(args["video"]).resolve():
        parser.error("output must not overwrite source video")
    clip = capture_video(**args)
    clip.save(output)
    print(json.dumps(clip.report(), indent=2))


if __name__ == "__main__":
    main()
