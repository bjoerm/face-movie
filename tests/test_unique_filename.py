"""Tests for deduplicating existing output video filenames."""

from __future__ import annotations

from pathlib import Path

from face_movie.generate_video.generate_video import resolve_unique_output_path


def test_resolve_unique_output_path_when_free(tmp_path: Path) -> None:
    target = tmp_path / "20270101 - Jennifer (10sec, 5pics) - Face Movie.mp4"
    assert resolve_unique_output_path(target) == target


def test_resolve_unique_output_path_increments(tmp_path: Path) -> None:
    base = tmp_path / "20270101 - Jennifer (10sec, 5pics) - Face Movie.mp4"
    base.write_bytes(b"first")
    first_dup = tmp_path / "20270101 - Jennifer (10sec, 5pics) - Face Movie-1.mp4"
    assert resolve_unique_output_path(base) == first_dup

    first_dup.write_bytes(b"second")
    second_dup = tmp_path / "20270101 - Jennifer (10sec, 5pics) - Face Movie-2.mp4"
    assert resolve_unique_output_path(base) == second_dup
