"""Geometric similarity alignment and canvas framing ('preserve' and 'face_crop')."""

from __future__ import annotations

from typing import Literal

import cv2
import numpy as np


def compute_reference_eye_distance(target_height: int, mode: Literal["preserve", "face_crop"], focus_on_face: float) -> float:
    """Compute the constant target inter-ocular distance in output pixels."""
    base_ratio = 0.24 if mode == "face_crop" else 0.12
    return target_height * base_ratio / (1.0 + 0.5 * (1.0 - focus_on_face))


def build_reference_landmarks(
    target_width: int,
    target_height: int,
    mode: Literal["preserve", "face_crop"],
    focus_on_face: float,
) -> dict[str, tuple[float, float]]:
    """
    Build the canonical 4-point face template in output canvas coordinates.
    Eye line is horizontally centered and placed slightly above vertical center.
    """
    d_eye = compute_reference_eye_distance(target_height, mode, focus_on_face)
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
    focus_on_face: float,
) -> np.ndarray:
    """
    Estimate a 2x3 similarity transform (rotation + uniform scale + translation)
    mapping source face landmarks onto the canonical reference geometry.
    """
    ref = build_reference_landmarks(target_width, target_height, mode, focus_on_face)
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


def build_initial_canvas(
    image_rgb: np.ndarray,
    target_width: int,
    target_height: int,
    background: Literal["blurred", "black"],
) -> np.ndarray:
    """Build the canvas the first photo is drawn onto ('blurred' self-fill or plain black)."""
    if background == "blurred":
        return _build_blurred_background(image_rgb, target_width, target_height)
    return np.zeros((target_height, target_width, 3), dtype=np.uint8)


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


def apply_face_focus_desaturation(
    layer_rgb: np.ndarray,
    face_oval: list[tuple[float, float]] | tuple[tuple[float, float], ...],
    matrix: np.ndarray,
    surround_saturation: float,
) -> np.ndarray:
    """
    Keep the head region around the detected face oval in normal color while reducing
    saturation on the rest of the photo.

    The polygon is warped through the same 2x3 similarity matrix as the layer so the mask
    follows rotation and scaling exactly. Because MediaPipe's face oval stops at the
    forehead, it is expanded asymmetrically (more upward for hair/hats, slightly outward
    for ears/side hair) and blurred generously for a soft, natural vignette.
    """
    if surround_saturation >= 1.0 or len(face_oval) < 3:
        return layer_rgb

    pts = np.asarray(face_oval, dtype=np.float64)
    homogeneous = np.hstack([pts, np.ones((len(pts), 1), dtype=np.float64)])
    canvas_pts = homogeneous @ matrix.astype(np.float64).T

    # Expand asymmetrically around the oval center so hair and hats above the forehead
    # are included without pushing too far down onto the torso.
    cx = float(canvas_pts[:, 0].mean())
    cy = float(canvas_pts[:, 1].mean())
    dx = canvas_pts[:, 0] - cx
    dy = canvas_pts[:, 1] - cy
    expanded_x = cx + dx * 1.32
    expanded_y = np.where(dy < 0.0, cy + dy * 1.65, cy + dy * 1.12)
    head_pts = np.column_stack([expanded_x, expanded_y]).round().astype(np.int32)

    h, w = layer_rgb.shape[:2]
    face_mask = np.zeros((h, w), dtype=np.float32)
    cv2.fillPoly(face_mask, [head_pts], 1.0)

    face_width = float(canvas_pts[:, 0].max() - canvas_pts[:, 0].min())
    kernel = max(25, int(round(face_width * 0.45)) | 1)
    face_mask = cv2.GaussianBlur(face_mask, (kernel, kernel), 0)

    rgb_f = layer_rgb.astype(np.float32)
    gray = cv2.cvtColor(layer_rgb, cv2.COLOR_RGB2GRAY).astype(np.float32)[:, :, None]
    desaturated = gray + (rgb_f - gray) * float(surround_saturation)
    blended = rgb_f * face_mask[:, :, None] + desaturated * (1.0 - face_mask[:, :, None])
    return np.clip(blended, 0, 255).astype(np.uint8)


def render_photo_layer(
    image_rgb: np.ndarray,
    landmarks: dict[str, tuple[float, float]],
    target_width: int,
    target_height: int,
    mode: Literal["preserve", "face_crop"],
    focus_on_face: float,
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """
    Warp image_rgb onto the output canvas.

    Returns the similarity matrix, the warped RGB layer, and its coverage mask
    (255 inside the source photo, 0 outside).
    """
    matrix = estimate_similarity_transform(landmarks, target_width, target_height, mode, focus_on_face)
    ih, iw = image_rgb.shape[:2]

    layer = cv2.warpAffine(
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
    return matrix, layer, mask


def _outward_normals(quad: np.ndarray) -> np.ndarray:
    """Outward unit normals for each edge of a convex quad, in image coordinates."""
    centroid = quad.mean(axis=0)
    normals = np.empty_like(quad, dtype=np.float64)
    count = len(quad)
    for i in range(count):
        edge = quad[(i + 1) % count] - quad[i]
        length = float(np.linalg.norm(edge))
        normal = np.array([edge[1], -edge[0]], dtype=np.float64) / max(length, 1e-9)
        edge_mid = (quad[i] + quad[(i + 1) % count]) / 2.0
        if float(np.dot(normal, edge_mid - centroid)) < 0.0:
            normal = -normal
        normals[i] = normal
    return normals


def expanded_photo_quad(
    matrix: np.ndarray,
    image_height: int,
    image_width: int,
    border_width: int,
) -> np.ndarray:
    """
    Compute the photo's four canvas corners expanded outward by border_width pixels.

    The transform is a similarity transform, so the warped photo is a rotated rectangle;
    corners are offset along the miter bisector so the resulting frame has a constant
    output-space width regardless of the photo's scale or roll.
    """
    corners = np.array(
        [[0.0, 0.0], [float(image_width), 0.0], [float(image_width), float(image_height)], [0.0, float(image_height)]],
        dtype=np.float64,
    )
    homogeneous = np.hstack([corners, np.ones((4, 1), dtype=np.float64)])
    quad = homogeneous @ matrix.astype(np.float64).T

    if border_width <= 0:
        return quad

    normals = _outward_normals(quad)
    expanded = np.empty_like(quad)
    for i in range(4):
        n_prev = normals[(i - 1) % 4]
        n_next = normals[i]
        bisector = n_prev + n_next
        if float(np.linalg.norm(bisector)) < 1e-9:
            expanded[i] = quad[i] + n_next * float(border_width)
            continue
        bisector = bisector / float(np.linalg.norm(bisector))
        cos_half_angle = float(np.dot(bisector, n_next))
        expanded[i] = quad[i] + bisector * (float(border_width) / max(cos_half_angle, 1e-6))
    return expanded


def _fill_quad(canvas: np.ndarray, quad: np.ndarray, color: tuple[int, int, int]) -> None:
    """Fill a convex quad on canvas in place."""
    points = np.round(quad).astype(np.int32)
    cv2.fillConvexPoly(canvas, points, color, lineType=cv2.LINE_AA)


def _dim_lut(factor: float) -> np.ndarray:
    """
    256-entry uint8 table for dimming a canvas.

    The values are truncated exactly like 'np.clip(canvas.astype(np.float32) * factor, 0, 255).astype(np.uint8)',
    so a LUT lookup and the float multiply cannot differ by a single level.
    """
    return np.clip(np.arange(256, dtype=np.float32) * np.float32(factor), 0, 255).astype(np.uint8)


def _quad_bbox(quad: np.ndarray, canvas_height: int, canvas_width: int, pad: int = 2) -> tuple[int, int, int, int]:
    """Row/column window a quad occupies on the canvas, padded for warp anti-aliasing."""
    x0 = max(0, int(np.floor(quad[:, 0].min())) - pad)
    x1 = min(canvas_width, int(np.ceil(quad[:, 0].max())) + pad + 1)
    y0 = max(0, int(np.floor(quad[:, 1].min())) - pad)
    y1 = min(canvas_height, int(np.ceil(quad[:, 1].max())) + pad + 1)
    return y0, y1, x0, x1


def _mask_bbox(mask: np.ndarray) -> tuple[int, int, int, int] | None:
    """Row/column window the coverage mask actually touches, or None when it covers nothing."""
    rows = np.flatnonzero(mask.any(axis=1))
    if rows.size == 0:
        return None
    cols = np.flatnonzero(mask.any(axis=0))
    if cols.size == 0:
        return None
    return int(rows[0]), int(rows[-1]) + 1, int(cols[0]), int(cols[-1]) + 1


def _composite_plan(layer_mask: np.ndarray, box: tuple[int, int, int, int] | None):
    """
    Pre-compute what a layer covers inside its bounding box, so one plan can be applied to several canvases.

    Pixels with mask 255 are a plain copy of the layer and pixels with mask 0 keep the base untouched; only
    the anti-aliased boundary (0 < mask < 255) needs the float blend. That is why the float32 pass over the
    whole canvas of the naive implementation is not needed.
    """
    if box is None:
        return None
    y0, y1, x0, x1 = box
    if y0 >= y1 or x0 >= x1:
        return None
    window = layer_mask[y0:y1, x0:x1]
    inside = window == 255
    edge = (window > 0) & (window < 255)
    edge_points = np.nonzero(edge)
    alpha = (window[edge].astype(np.float32) / 255.0)[..., None] if edge_points[0].size else None
    return y0, y1, x0, x1, inside, edge_points, alpha


def _apply_composite(base_rgb: np.ndarray, layer_rgb: np.ndarray, plan) -> None:
    """Composite a warped photo layer over base_rgb in place using a pre-computed coverage plan."""
    if plan is None:
        return
    y0, y1, x0, x1, inside, edge_points, alpha = plan
    base_window = base_rgb[y0:y1, x0:x1]
    layer_window = layer_rgb[y0:y1, x0:x1]
    np.copyto(base_window, layer_window, where=inside[..., None])
    if edge_points[0].size:
        base_window[edge_points] = np.clip(
            layer_window[edge_points].astype(np.float32) * alpha
            + base_window[edge_points].astype(np.float32) * (1.0 - alpha),
            0,
            255,
        ).astype(np.uint8)


def _composite_plan_for(
    layer_mask: np.ndarray,
    quad: np.ndarray | None,
    canvas_height: int,
    canvas_width: int,
):
    """Coverage plan of a layer, limited to the window the quad (or the mask itself) occupies."""
    box = _quad_bbox(quad, canvas_height, canvas_width) if quad is not None else _mask_bbox(layer_mask)
    return _composite_plan(layer_mask, box)


def render_stacked_frame(
    canvas_rgb: np.ndarray,
    layer_rgb: np.ndarray,
    layer_mask: np.ndarray,
    quad: np.ndarray | None,
    border_width: int,
    background_dim: float,
) -> tuple[np.ndarray, np.ndarray]:
    """
    Render one frame from the accumulated canvas plus the current photo layer.

    Returns (frame, updated_canvas). The returned canvas keeps the accumulated photos at
    full brightness, so background_dim is applied once per frame and never compounds
    across photos.
    """
    # The current photo's own border stays at full brightness; only previously accumulated
    # content is dimmed, so the dimming factor never compounds across photos.
    canvas_height, canvas_width = canvas_rgb.shape[:2]
    plan = _composite_plan_for(layer_mask, quad, canvas_height, canvas_width)

    frame = cv2.LUT(canvas_rgb, _dim_lut(background_dim))
    updated_canvas = canvas_rgb.copy()
    if border_width > 0 and quad is not None:
        _fill_quad(frame, quad, (255, 255, 255))
        _fill_quad(updated_canvas, quad, (255, 255, 255))

    _apply_composite(frame, layer_rgb, plan)
    _apply_composite(updated_canvas, layer_rgb, plan)

    return frame, updated_canvas


def render_frame_from_layer(
    base_rgb: np.ndarray,
    layer_rgb: np.ndarray,
    layer_mask: np.ndarray,
    quad: np.ndarray | None,
    border_width: int,
) -> np.ndarray:
    """
    Draw one already warped photo layer (plus its optional white border) onto a copy of base_rgb.

    Used by the render stage, where the layer was prepared in a worker process and only the canvas work is left.
    """
    frame = base_rgb.copy()
    if border_width > 0 and quad is not None:
        _fill_quad(frame, quad, (255, 255, 255))

    _apply_composite(frame, layer_rgb, _composite_plan_for(layer_mask, quad, base_rgb.shape[0], base_rgb.shape[1]))
    return frame


def render_aligned_frame(
    image_rgb: np.ndarray,
    landmarks: dict[str, tuple[float, float]],
    target_width: int,
    target_height: int,
    mode: Literal["preserve", "face_crop"],
    background: Literal["blurred", "black"],
    focus_on_face: float,
    border_width: int = 0,
) -> np.ndarray:
    """
    Align image_rgb to the canonical face geometry and render it onto a fresh
    (target_height, target_width, 3) RGB background. Used when previous photos are
    not stacked onto the canvas.
    """
    matrix, layer, mask = render_photo_layer(image_rgb, landmarks, target_width, target_height, mode, focus_on_face)

    if np.all(mask == 255):
        return layer

    quad = expanded_photo_quad(matrix, image_rgb.shape[0], image_rgb.shape[1], border_width)
    base = build_initial_canvas(image_rgb, target_width, target_height, background)
    return render_frame_from_layer(base, layer, mask, quad, border_width)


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
