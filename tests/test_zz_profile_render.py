"""Temporary profiling test (deleted after the measurement) for the render stage."""

from __future__ import annotations

import json
import time
from pathlib import Path

import cv2
from moviepy import VideoClip

from face_movie.main import load_config
from face_movie.check_images.check_images import check_and_process_images
from face_movie.generate_video import generate_video as gv
from face_movie.generate_video import layers as gl
from face_movie.generate_video import timeline as tl
from face_movie.read_images.digikam_db import read_images_from_digikam_db
from face_movie.read_images.digikam_temp_db import default_temp_dir, temporary_digikam_database

TIMES: dict[str, list[float]] = {}
ORIGINALS: dict[tuple[object, str], object] = {}


def _timed(owner, attr: str) -> None:
    func = getattr(owner, attr)
    ORIGINALS[(owner, attr)] = func

    def wrapper(*args, **kwargs):
        t0 = time.perf_counter()
        out = func(*args, **kwargs)
        TIMES.setdefault(attr, []).append(time.perf_counter() - t0)
        return out

    setattr(owner, attr, wrapper)


def _unpatch_all() -> None:
    for (owner, attr), func in ORIGINALS.items():
        setattr(owner, attr, func)


def test_profile_render_stage() -> None:
    config = load_config(Path("config.toml"))
    print(
        f"video={config.video.width}x{config.video.height}@{config.video.fps}fps "
        f"hold={config.video.seconds_per_photo} fade={config.video.transition_seconds} "
        f"stack={config.framing.stack_previous_photos} border={config.framing.photo_border_width} "
        f"bg={config.framing.background} timeline={config.timeline.enabled}"
    )

    t0 = time.perf_counter()
    temp_dir = default_temp_dir(Path("config.toml").resolve().parent)
    with temporary_digikam_database(config.paths.digikam_db_path, temp_dir) as db_copy:
        images_raw = read_images_from_digikam_db(
            db_copy,
            config.person.name,
            excluded_names=config.person.exclude,
            album_root_override=config.paths.digikam_album_root,
        )
    read_s = time.perf_counter() - t0

    t1 = time.perf_counter()
    result = check_and_process_images(images_raw, config, show_progress=False)
    check_s = time.perf_counter() - t1
    accepted = result.accepted
    print(f"[stage] read {read_s:.2f}s | check {check_s:.2f}s | accepted {len(accepted)}")

    t2 = time.perf_counter()
    for img in accepted:
        img.load_bytes()
    attach_s = time.perf_counter() - t2
    print(f"[attach] {len(accepted)} files read serially: {attach_s:.2f}s")

    # Worker processes are spawned on Windows, so per-function patches only cover the caller-side work;
    # the worker-side cost shows up in the stage timings 'create_face_movie' prints itself.
    for attr in ("render_photo_layer", "build_initial_canvas", "expanded_photo_quad", "render_debug_overlay", "decode_upright_rgb"):
        if hasattr(gl, attr):
            _timed(gl, attr)
    for attr in ("render_stacked_frame", "render_frame_from_layer"):
        if hasattr(gv, attr):
            _timed(gv, attr)
    _timed(cv2, "imwrite")
    _timed(VideoClip, "write_videofile")
    _timed(tl.TimelineOverlay, "apply")

    out_path = Path("temp") / "bench_render.mp4"
    t3 = time.perf_counter()
    produced = gv.create_face_movie(accepted, config, output_path=out_path, show_progress=False)
    render_s = time.perf_counter() - t3
    _unpatch_all()
    print(f"[render] total {render_s:.2f}s -> {produced}")

    rows = []
    for name, vals in TIMES.items():
        total = sum(vals)
        rows.append((name, len(vals), total, total / max(len(vals), 1) * 1000.0))
    for name, n, total, avg_ms in sorted(rows, key=lambda r: -r[2]):
        print(f"  {name:<24} calls={n:<6} total={total:8.2f}s avg={avg_ms:8.2f} ms")

    Path("temp/bench_render_result.json").write_text(
        json.dumps(
            {
                "accepted": len(accepted),
                "read_s": read_s,
                "check_s": check_s,
                "attach_s": attach_s,
                "render_s": render_s,
                "steps": {k: [len(v), sum(v)] for k, v in TIMES.items()},
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    print("wrote temp/bench_render_result.json")
