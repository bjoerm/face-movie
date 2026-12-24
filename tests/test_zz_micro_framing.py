"""Temporary micro-benchmark (deleted afterwards) for the stacked-canvas compositing."""

from __future__ import annotations

import time

import cv2
import numpy as np

from face_movie.generate_video.framing import render_stacked_frame

H, W = 1600, 1200
rng = np.random.default_rng(7)
_CORNERS = np.array([[60, 60], [1140, 220], [1080, 1540], [120, 1400]], dtype=np.float64)


def _make_inputs():
    canvas = rng.integers(0, 256, size=(H, W, 3), dtype=np.uint8)
    layer = rng.integers(0, 256, size=(H, W, 3), dtype=np.uint8)
    mask = np.zeros((H, W), dtype=np.uint8)
    # A rotated quad so the mask carries a real anti-aliased 0 < mask < 255 boundary band.
    cv2.fillConvexPoly(mask, np.round(_CORNERS).astype(np.int32), 255, lineType=cv2.LINE_AA)
    return canvas, layer, mask


def _naive(canvas, layer, mask, quad, border_width: int, dim: float):
    """The straightforward float32 implementation the shipped composite replaced."""
    frame = np.clip(canvas.astype(np.float32) * dim, 0, 255).astype(np.uint8)
    updated_canvas = canvas.copy()
    if border_width > 0 and quad is not None:
        pts = np.round(quad).astype(np.int32)
        cv2.fillConvexPoly(frame, pts, (255, 255, 255), lineType=cv2.LINE_AA)
        cv2.fillConvexPoly(updated_canvas, pts, (255, 255, 255), lineType=cv2.LINE_AA)

    alpha = (mask.astype(np.float32) / 255.0)[..., None]
    f1 = layer.astype(np.float32) * alpha + frame.astype(np.float32) * (1.0 - alpha)
    out_frame = np.clip(f1, 0, 255).astype(np.uint8)

    f2 = layer.astype(np.float32) * alpha + updated_canvas.astype(np.float32) * (1.0 - alpha)
    out_canvas = np.clip(f2, 0, 255).astype(np.uint8)
    return out_frame, out_canvas


def test_micro_bench() -> None:
    canvas, layer, mask = _make_inputs()
    quad = _CORNERS.mean(axis=0) + (_CORNERS - _CORNERS.mean(axis=0)) * 1.02  # border quad around the photo quad

    ref_frame, ref_canvas = _naive(canvas, layer, mask, quad, 10, 0.75)
    frame, updated = render_stacked_frame(canvas, layer, mask, quad, border_width=10, background_dim=0.75)
    print("frame max diff:", int(np.abs(frame.astype(np.int16) - ref_frame.astype(np.int16)).max()))
    print("canvas max diff:", int(np.abs(updated.astype(np.int16) - ref_canvas.astype(np.int16)).max()))

    for name, func in (
        ("naive", lambda: _naive(canvas, layer, mask, quad, 10, 0.75)),
        ("shipped", lambda: render_stacked_frame(canvas, layer, mask, quad, border_width=10, background_dim=0.75)),
    ):
        func()
        t0 = time.perf_counter()
        for _ in range(20):
            func()
        dt = (time.perf_counter() - t0) / 20
        print(f"{name:<12} {dt * 1000:7.2f} ms per call")
