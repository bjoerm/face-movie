"""MediaPipe FaceLandmarker integration constrained to digiKam face regions."""

from __future__ import annotations

import math
import os
import re
import sys
import tempfile
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Iterator

import mediapipe as mp
import numpy as np
from mediapipe.tasks.python import BaseOptions
from mediapipe.tasks.python.vision import FaceLandmarker, FaceLandmarkerOptions, RunningMode

# MediaPipe 478-point FaceLandmarker indices
LEFT_EYE_INDICES = (33, 133, 159, 145)   # Viewer's left eye (subject's right eye)
RIGHT_EYE_INDICES = (362, 263, 386, 374) # Viewer's right eye (subject's left eye)
NOSE_TIP_INDEX = 1
MOUTH_LEFT_INDEX = 61
MOUTH_RIGHT_INDEX = 291


@dataclass(frozen=True)
class FaceLandmarksResult:
    """Extracted key facial landmarks in upright image pixel coordinates."""

    left_eye: tuple[float, float]
    right_eye: tuple[float, float]
    nose_tip: tuple[float, float]
    mouth_left: tuple[float, float]
    mouth_right: tuple[float, float]
    mouth_center: tuple[float, float]
    inter_ocular_px: float
    roll_deg: float
    yaw_ratio: float
    inside_region_ratio: float

    def as_dict(self) -> dict[str, tuple[float, float]]:
        return {
            "left_eye": self.left_eye,
            "right_eye": self.right_eye,
            "nose_tip": self.nose_tip,
            "mouth_left": self.mouth_left,
            "mouth_right": self.mouth_right,
            "mouth_center": self.mouth_center,
        }


# MediaPipe/LiteRT logs its model-startup chatter from C++ straight to file descriptor 2,
# so neither the logging module nor the usual log-level env variables can silence it.
# The known INFO messages are listed here explicitly, which keeps real warnings and errors
# visible. To see the original MediaPipe output again (e.g. while debugging landmark detection),
# remove the `with _silence_litert_noise():` line in LandmarkDetector.__init__.
_LITERT_NOISE_RE = re.compile(
    r"^(?:INFO:\s*)*"
    r"(?:"
    r"(?:\[[\w.]+\.cc:\d+\]\s+)?"
    r"(?:Creating LiteRT environment with options"
    r"|RegisterAccelerator: ptr=[0-9A-Fa-f]+, name=\w+"
    r"|DestroyAccelerator: ptr=[0-9A-Fa-f]+, name=\w+"
    r"|XNNPACK CPU accelerator registered\."
    r"|Flatbuffer model initialized directly from incoming litert model\."
    r"|Created TensorFlow Lite XNNPACK delegate for CPU\.?"
    r")"
    r"|)$"
)


@contextmanager
def _silence_litert_noise() -> Iterator[None]:
    """Drop the known MediaPipe/LiteRT INFO lines that are written to stderr at C++ level."""
    sys.stderr.flush()
    real_stderr_fd = os.dup(2)
    handle, capture_name = tempfile.mkstemp(prefix="litert_stderr_", suffix=".log")
    try:
        os.dup2(handle, 2)
        yield
    finally:
        os.dup2(real_stderr_fd, 2)
        os.close(handle)
        os.close(real_stderr_fd)
        try:
            with open(capture_name, "r", encoding="utf-8", errors="replace") as capture:
                captured = capture.read()
            os.remove(capture_name)
        except OSError:
            return
        for line in captured.splitlines():
            if line.strip() and not _LITERT_NOISE_RE.match(line.strip()):
                sys.stderr.write(line + "\n")
        sys.stderr.flush()


def ensure_landmark_model(model_path: Path) -> None:
    """Fail fast in the parent process if the MediaPipe model file is missing."""
    if not model_path.is_file():
        raise FileNotFoundError(
            f"MediaPipe FaceLandmarker model not found at '{model_path}'. "
            "Please place 'face_landmarker.task' at alignment.landmark_model_path."
        )


class LandmarkDetector:
    """Wrapper around MediaPipe FaceLandmarker."""

    def __init__(self, model_path: Path) -> None:
        if not model_path.is_file():
            raise FileNotFoundError(
                f"MediaPipe FaceLandmarker model not found at '{model_path}'. "
                "Please place 'face_landmarker.task' at alignment.landmark_model_path."
            )
        options = FaceLandmarkerOptions(
            base_options=BaseOptions(model_asset_path=str(model_path)),
            running_mode=RunningMode.IMAGE,
            num_faces=3,
            output_face_blendshapes=False,
            output_facial_transformation_matrixes=False,
        )
        with _silence_litert_noise():
            self._landmarker = FaceLandmarker.create_from_options(options)

    def close(self) -> None:
        with _silence_litert_noise():
            self._landmarker.close()

    def __enter__(self) -> LandmarkDetector:
        return self

    def __exit__(self, *args: object) -> None:
        self.close()

    def detect_in_region(
        self,
        image_rgb: np.ndarray,
        face_region: tuple[int, int, int, int],
        pad_ratio: float = 0.35,
    ) -> FaceLandmarksResult | None:
        """
        Detect facial landmarks strictly within (or maximally overlapping) the digiKam face_region.
        Returns None if no plausible face landmarks are found inside the region.
        """
        ih, iw = image_rgb.shape[:2]
        fx, fy, fw, fh = face_region
        pad = int(round(max(fw, fh) * pad_ratio))

        x1 = max(0, fx - pad)
        y1 = max(0, fy - pad)
        x2 = min(iw, fx + fw + pad)
        y2 = min(ih, fy + fh + pad)

        if x2 <= x1 or y2 <= y1:
            return None

        crop = np.ascontiguousarray(image_rgb[y1:y2, x1:x2])
        ch, cw = crop.shape[:2]
        mp_img = mp.Image(image_format=mp.ImageFormat.SRGB, data=crop)
        result = self._landmarker.detect(mp_img)

        if not result.face_landmarks:
            return None

        best_candidate: tuple[float, list] | None = None
        rx1, ry1, rx2, ry2 = fx, fy, fx + fw, fy + fh

        for lm_list in result.face_landmarks:
            xs = [lm.x * cw + x1 for lm in lm_list]
            ys = [lm.y * ch + y1 for lm in lm_list]
            inside = sum(1 for px, py in zip(xs, ys) if rx1 <= px <= rx2 and ry1 <= py <= ry2)
            inside_ratio = inside / max(len(lm_list), 1)
            if best_candidate is None or inside_ratio > best_candidate[0]:
                best_candidate = (inside_ratio, lm_list)

        if best_candidate is None or best_candidate[0] < 0.25:
            return None

        inside_ratio, lm_list = best_candidate

        def pt(idx: int) -> tuple[float, float]:
            return (lm_list[idx].x * cw + x1, lm_list[idx].y * ch + y1)

        def avg_pts(indices: tuple[int, ...]) -> tuple[float, float]:
            pts = [pt(i) for i in indices]
            return (sum(p[0] for p in pts) / len(pts), sum(p[1] for p in pts) / len(pts))

        left_eye = avg_pts(LEFT_EYE_INDICES)
        right_eye = avg_pts(RIGHT_EYE_INDICES)
        nose_tip = pt(NOSE_TIP_INDEX)
        mouth_left = pt(MOUTH_LEFT_INDEX)
        mouth_right = pt(MOUTH_RIGHT_INDEX)
        mouth_center = ((mouth_left[0] + mouth_right[0]) / 2.0, (mouth_left[1] + mouth_right[1]) / 2.0)

        # Ensure left_eye is viewer-left; if swapped (extreme inversion), reject later in QA
        dx = right_eye[0] - left_eye[0]
        dy = right_eye[1] - left_eye[1]
        inter_ocular_px = math.hypot(dx, dy)
        roll_deg = math.degrees(math.atan2(dy, dx))

        eye_mid_x = (left_eye[0] + right_eye[0]) / 2.0
        yaw_ratio = abs(nose_tip[0] - eye_mid_x) / max(inter_ocular_px, 1e-6)

        return FaceLandmarksResult(
            left_eye=left_eye,
            right_eye=right_eye,
            nose_tip=nose_tip,
            mouth_left=mouth_left,
            mouth_right=mouth_right,
            mouth_center=mouth_center,
            inter_ocular_px=inter_ocular_px,
            roll_deg=roll_deg,
            yaw_ratio=yaw_ratio,
            inside_region_ratio=inside_ratio,
        )
