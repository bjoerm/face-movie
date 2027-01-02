"""Tests for landmark-based face focus desaturation."""

from __future__ import annotations

import numpy as np

from face_movie.check_images.landmarks import FACE_OVAL_INDICES
from face_movie.generate_video.framing import apply_face_focus_desaturation


def test_face_oval_indices_count() -> None:
    assert len(FACE_OVAL_INDICES) == 36


def test_surround_saturation_noop_at_one() -> None:
    img = np.full((100, 100, 3), (220, 40, 40), dtype=np.uint8)
    oval = [(30.0, 30.0), (70.0, 30.0), (70.0, 70.0), (30.0, 70.0)]
    mat = np.array([[1.0, 0.0, 0.0], [0.0, 1.0, 0.0]], dtype=np.float32)
    out = apply_face_focus_desaturation(img, oval, mat, surround_saturation=1.0)
    assert out is img


def test_surround_saturation_keeps_face_color_and_desaturates_outside() -> None:
    img = np.full((200, 200, 3), (220, 40, 40), dtype=np.uint8)
    oval = [(60.0, 50.0), (140.0, 50.0), (140.0, 150.0), (60.0, 150.0)]
    mat = np.array([[1.0, 0.0, 0.0], [0.0, 1.0, 0.0]], dtype=np.float32)
    out = apply_face_focus_desaturation(img, oval, mat, surround_saturation=0.0)

    # Inside the face oval center: stays strongly saturated red.
    r_in, g_in, b_in = out[100, 100]
    assert int(r_in) - int(g_in) > 150
    assert int(r_in) - int(b_in) > 150

    # Far outside the face oval: fully desaturated gray (R == G == B).
    r_out, g_out, b_out = out[5, 5]
    assert abs(int(r_out) - int(g_out)) <= 1
    assert abs(int(g_out) - int(b_out)) <= 1
