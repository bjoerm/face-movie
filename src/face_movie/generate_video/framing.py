"""Geometric similarity alignment and canvas framing ('preserve' and 'face_crop')."""

from __future__ import annotations

from typing import Literal

import cv2
import numpy as np


def compute_reference_eye_distance(target_height: int, mode: Literal["preserve", "face_crop"], face_margin: float) -> float:
    """Compute the constant target inter-ocular distance in output pixels."""
    base_ratio = 0.24 if mode == "face_crop" else 0.12
    return target_height * base_ratio / (1.0 + 0.5 * face_margin)


def build_reference_landmarks(
    target_width: int,
    target_height: int,
    mode: Literal["preserve", "face_crop"],
    face_margin: float,
) -> dict[str, tuple[float, float]]:
    """
    Build the canonical 4-point face template in output canvas coordinates.
    Eye line is horizontally centered and placed slightly above vertical center.
    """
    d_eye = compute_reference_eye_distance(target_height, mode, face_margin)
    cx = target_width / 2.0
    eye_y = target_height * (0.40 if mode == "face_crop" else 0.36)

    return {
        "left_eye": (cx - d_eye / 2.0, eye_y),
        "right_eye": (cx + d_eye / 2.0, eye_y),
        "nose_tip": (cx, eye_y + 0.58 * d_eye),
        "mouth_center": (cx, eye_y + 1.12 * d_eye),
    }


def estimate_similarity_transform(
    src_landmarks: dict[str, tuple[float, float]],
    target_width: int,
    target_height: int,
    mode: Literal["preserve", "face_crop"],
    face_margin: float,
) -> np.ndarray:
    """
    Estimate a 2x3 similarity transform (rotation + uniform scale + translation)
    mapping source face landmarks onto the canonical reference geometry.
    """
    ref = build_reference_landmarks(target_width, target_height, mode, face_margin)
    keys = ("left_eye", "right_eye", "nose_tip", "mouth_center")
    src_pts = np.array([src_landmarks[k] for k in keys], dtype=np.float32)
    dst_pts = np.array([ref[k] for k in keys], dtype=np.float32)

    matrix, _ = cv2.estimateAffinePartial2D(src_pts, dst_pts, method=cv2.LMEDS)
    if matrix is not None:
        return matrix.astype(np.float32)

    # Analytical 2-point similarity fallback using eye centers
    sl, sr = src_pts[0], src_pts[1]
    dl, dr = dst_pts[0], dst_pts[1]
    s_vec = sr - sl
    d_vec = dr - dl
    s_len = float(np.linalg.norm(s_vec))
    d_len = float(np.linalg.norm(d_vec))
    scale = d_len / max(s_len, 1e-6)
    angle = np.arctan2(d_vec[1], d_vec[0]) - np.arctan2(s_vec[1], s_vec[0])

    cos_a = scale * float(np.cos(angle))
    sin_a = scale * float(np.sin(angle))
    s_mid = (sl + sr) / 2.0
    d_mid = (dl + dr) / 2.0
    tx = float(d_mid[0] - (cos_a * s_mid[0] - sin_a * s_mid[1]))
    ty = float(d_mid[1] - (sin_a * s_mid[0] + cos_a * s_mid[1]))
    return np.array([[cos_a, -sin_a, tx], [sin_a, cos_a, ty]], dtype=np.float32)


def _build_blurred_background(image_rgb: np.ndarray, target_width: int, target_height: int) -> np.ndarray:
    """Create an aspect-preserving cover-scaled, heavily blurred background of the same photo."""
    ih, iw = image_rgb.shape[:2]
    scale = max(target_width / max(iw, 1), target_height / max(ih, 1))
    scaled_w = max(target_width, int(np.ceil(iw * scale)))
    scaled_h = max(target_height, int(np.ceil(ih * scale)))

    resized = cv2.resize(image_rgb, (scaled_w, scaled_h), interpolation=cv2.INTER_LINEAR)
    x0 = (scaled_w - target_width) // 2
    y0 = (scaled_h - target_height) // 2
    cropped = resized[y0 : y0 + target_height, x0 : x0 + target_width]

    k = max(31, int(min(target_width, target_height) * 0.09) | 1)
    blurred = cv2.GaussianBlur(cropped, (k, k), 0)
    # Slight darkening so foreground photo stands out cleanly
    return np.clip(blurred.astype(np.float32) * 0.85, 0, 255).astype(np.uint8)


def render_aligned_frame(
    image_rgb: np.ndarray,
    landmarks: dict[str, tuple[float, float]],
    target_width: int,
    target_height: int,
    mode: Literal["preserve", "face_crop"],
    background: Literal["blurred", "black"],
    face_margin: float,
) -> np.ndarray:
    """
    Align image_rgb to the canonical face geometry and render onto (target_height, target_width, 3) RGB.
    """
    matrix = estimate_similarity_transform(landmarks, target_width, target_height, mode, face_margin)
    ih, iw = image_rgb.shape[:2]

    fg = cv2.warpAffine(
        image_rgb,
        matrix,
        (target_width, target_height),
        flags=cv2.INTER_LANCZOS4,
        borderMode=cv2.BORDER_CONSTANT,
        borderValue=(0, 0, 0),
    )

    mask_src = np.full((ih, iw), 255, dtype=np.uint8)
    mask = cv2.warpAffine(
        mask_src,
        matrix,
        (target_width, target_height),
        flags=cv2.INTER_LINEAR,
        borderMode=cv2.BORDER_CONSTANT,
        borderValue=0,
    )

    if np.all(mask == 255):
        return fg

    if background == "blurred":
        bg = _build_blurred_background(image_rgb, target_width, target_height)
    else:
        bg = np.zeros((target_height, target_width, 3), dtype=np.uint8)

    alpha = (mask.astype(np.float32) / 255.0)[..., None]
    composited = fg.astype(np.float32) * alpha + bg.astype(np.float32) * (1.0 - alpha)
    return np.clip(composited, 0, 255).astype(np.uint8)


def render_debug_overlay(
    image_rgb: np.ndarray,
    face_region: tuple[int, int, int, int],
    landmarks: dict[str, tuple[float, float]] | None,
) -> np.ndarray:
    """Draw the digiKam face region (green) and detected landmarks (red) for visual debugging."""
    vis = image_rgb.copy()
    fx, fy, fw, fh = face_region
    cv2.rectangle(vis, (fx, fy), (fx + fw, fy + fh), (0, 255, 0), max(2, min(vis.shape[:2]) // 300))
    if landmarks:
        radius = max(3, min(vis.shape[:2]) // 200)
        for pt in landmarks.values():
            cv2.circle(vis, (int(round(pt[0])), int(round(pt[1]))), radius, (255, 40, 40), -1)
    return vis
