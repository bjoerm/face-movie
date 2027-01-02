"""CLI entry point and pipeline orchestration for face-movie."""

from __future__ import annotations

import argparse
import json
import sys
import time
import tomllib
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from face_movie.check_images.check_images import CheckResult, check_and_process_images, resolve_cpu_workers
from face_movie.generate_video.generate_video import build_video_filename, compute_total_video_duration, create_face_movie, resolve_unique_output_path, sort_images_chronologically
from face_movie.pydantic_models.pydantic_models import FaceMovieConfig
from face_movie.read_images.digikam_db import read_images_from_digikam_db
from face_movie.read_images.digikam_schema import DigiKamDatabaseError, validate_digikam_database
from face_movie.read_images.digikam_temp_db import default_temp_dir, temporary_digikam_database
from face_movie.read_images.exclude_persons import filter_excluded_persons
from face_movie.read_images.read_images import read_images_from_folder


def _resolve_relative_path(base_dir: Path, path: Path) -> Path:
    return path if path.is_absolute() else (base_dir / path)


def load_config(config_path: Path) -> FaceMovieConfig:
    """Load and validate TOML configuration, resolving relative paths against config_path.parent."""
    if not config_path.is_file():
        raise FileNotFoundError(f"Configuration file not found: '{config_path}'. Provide a valid path via --config or create config.toml in the project root.")

    try:
        with open(config_path, "rb") as f:
            raw_data: dict[str, Any] = tomllib.load(f)
    except tomllib.TOMLDecodeError as exc:
        raise ValueError(f"Invalid TOML syntax in '{config_path}': {exc}") from exc

    try:
        cfg = FaceMovieConfig.model_validate(raw_data)
    except ValidationError as exc:
        raise ValueError(f"Invalid configuration in '{config_path}':\n{exc}") from exc

    base_dir = config_path.resolve().parent
    cfg.paths.input_dir = _resolve_relative_path(base_dir, cfg.paths.input_dir)
    cfg.paths.output_dir = _resolve_relative_path(base_dir, cfg.paths.output_dir)
    if cfg.paths.digikam_db_path is not None:
        cfg.paths.digikam_db_path = _resolve_relative_path(base_dir, cfg.paths.digikam_db_path)
    if cfg.paths.digikam_album_root is not None:
        cfg.paths.digikam_album_root = _resolve_relative_path(base_dir, cfg.paths.digikam_album_root)
    cfg.alignment.aligned_images_dir = _resolve_relative_path(base_dir, cfg.alignment.aligned_images_dir)
    cfg.alignment.landmark_model_path = _resolve_relative_path(base_dir, cfg.alignment.landmark_model_path)
    cfg.metadata.report_path = _resolve_relative_path(base_dir, cfg.metadata.report_path)
    return cfg


def write_report(result: CheckResult, config: FaceMovieConfig, dropped_by_exclude: list[tuple[Path, list[str]]] | None = None) -> Path:
    """Write a JSON processing report with accepted and excluded image details."""
    report_path = config.metadata.report_path
    report_path.parent.mkdir(parents=True, exist_ok=True)
    sorted_accepted = sort_images_chronologically(result.accepted)

    reason_counts = dict(result.summary.excluded_by_reason)
    if dropped_by_exclude:
        reason_counts["excluded_person_present"] = reason_counts.get("excluded_person_present", 0) + len(dropped_by_exclude)

    excluded_entries = [
        {
            "path": str(ex.path),
            "reason_code": ex.reason_code,
            "reason_message": ex.reason_message,
            "details": ex.details,
        }
        for ex in result.excluded
    ]
    for path, names in dropped_by_exclude or []:
        excluded_entries.append(
            {
                "path": str(path),
                "reason_code": "excluded_person_present",
                "reason_message": "Photo also shows an explicitly excluded person.",
                "details": {"excluded_persons": names},
            }
        )

    payload = {
        "person": config.person.name,
        "exclude": config.person.exclude,
        "summary": {
            "total_found": result.summary.total_found,
            "person_matched": result.summary.person_matched,
            "accepted": result.summary.accepted,
            "excluded_by_reason": reason_counts,
            "missing_date_count": result.summary.missing_date_count,
            "checked": result.summary.checked,
            "skipped_by_sampling": result.summary.skipped_by_sampling,
        },
        "accepted": [
            {
                "path": str(img.path),
                "person_name": img.person_name,
                "region_source": img.region_source,
                "face_region": list(img.face_region),
                "face_resolution": list(img.face_resolution),
                "image_resolution": list(img.image_resolution),
                "creation_date": img.creation_date.isoformat() if img.creation_date else None,
                "date_source": img.date_source,
                "exif_orientation": img.exif_orientation,
                "qa_details": img.qa_details,
            }
            for img in sorted_accepted
        ],
        "excluded": excluded_entries,
    }
    report_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    return report_path


def print_summary(result: CheckResult, dry_run: bool = False) -> None:
    """Print a human-readable summary of processed images."""
    s = result.summary
    print("\n--- Summary ---")
    print(f"Found images      : {s.total_found}")
    print(f"Person matched    : {s.person_matched}")
    print(f"Accepted          : {s.accepted}")
    print(f"Missing date tags : {s.missing_date_count}")
    if s.skipped_by_sampling:
        print(f"Checked / skipped : {s.checked} opened, {s.skipped_by_sampling} never read (quarter sampling)")
    if s.excluded_by_reason:
        print("Excluded by reason:")
        for reason, count in sorted(s.excluded_by_reason.items()):
            print(f"  - {reason}: {count}")

    if dry_run:
        print("\n[Dry-Run] Accepted images (chronological):")
        for img in sort_images_chronologically(result.accepted):
            dt_str = img.creation_date.isoformat() if img.creation_date else f"NO_DATE ({img.date_source})"
            print(f"  + {img.path} | person={img.person_name} | region={img.face_region} ({img.region_source}) | date={dt_str}")
        if result.excluded:
            print("\n[Dry-Run] Excluded images:")
            for ex in result.excluded:
                print(f"  - {ex.path} | {ex.reason_code}: {ex.reason_message}")


def _format_duration(seconds: float, *, use_minutes: bool = False) -> str:
    """Format an elapsed duration in whole seconds, optionally switching to 'Xmin, Y sec'."""
    total_sec = int(round(max(seconds, 0.0)))
    if use_minutes and total_sec >= 60:
        minutes, secs = divmod(total_sec, 60)
        return f"{minutes}min, {secs} sec"
    return f"{total_sec} sec"


def print_performance_summary(steps: list[tuple[str, float]], total_seconds: float) -> None:
    """Print a concise per-step runtime overview and total elapsed time."""
    print("\n--- Performance Summary ---")
    for label, elapsed in steps:
        print(f"  * {label} ({_format_duration(elapsed)})")
    print(f"  * === Total: {_format_duration(total_seconds, use_minutes=True)} ===")


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Create an aligned face-movie MP4 from digiKam-tagged photos.")
    parser.add_argument("--config", type=Path, default=Path("config.toml"), help="Path to TOML configuration file.")
    parser.add_argument("--dry-run", action="store_true", help="Inspect metadata, regions, and QA without rendering video.")
    parser.add_argument("--person", type=str, default=None, help="Override person.name from TOML.")
    parser.add_argument("--exclude-person", action="append", default=None, metavar="NAME", help="Exclude persons that must not share a photo with the target person. Repeat the flag for several names; overrides person.exclude from TOML.")
    parser.add_argument("--input-dir", type=Path, default=None, help="Override paths.input_dir from TOML.")
    parser.add_argument("--input-source", choices=["folder", "digikam_db"], default=None, help="Override paths.input_source from TOML.")
    parser.add_argument("--digikam-db", type=Path, default=None, help="Override paths.digikam_db_path from TOML (digiKam SQLite database file).")
    parser.add_argument("--output-dir", type=Path, default=None, help="Override paths.output_dir from TOML (directory for the generated MP4).")
    parser.add_argument("--mode", choices=["preserve", "face_crop"], default=None, help="Override framing.mode from TOML.")
    parser.add_argument("--min-face-size", type=int, default=None, help="Override quality.min_face_size_px from TOML.")
    parser.add_argument("--check-visibility", action=argparse.BooleanOptionalAction, default=None, help="Enable/disable quality.check_visibility.")
    parser.add_argument("--cpu-workers", type=int, default=None, help="Override performance.cpu_workers (number of worker processes for image checking).")
    return parser


def _run_for_person(
    config: FaceMovieConfig,
    person_name: str,
    args: argparse.Namespace,
    *,
    db_copy: Path | None = None,
    startup_seconds: float = 0.0,
) -> int:
    run_t0 = time.perf_counter()
    perf_steps: list[tuple[str, float]] = [("Start up", startup_seconds)]
    run_config = config.model_copy(update={"person": config.person.model_copy(update={"name": person_name})})

    print(f"Target person : {person_name}")
    if run_config.person.exclude:
        print(f"Excludes      : {', '.join(run_config.person.exclude)}")
    if run_config.paths.input_source == "digikam_db":
        print(f"Image source  : digiKam DB {run_config.paths.digikam_db_path}")
    else:
        print(f"Input folder  : {run_config.paths.input_dir} (recursive={run_config.paths.recursive})")
    print(f"CPU workers   : {resolve_cpu_workers(run_config)}")

    read_t0 = time.perf_counter()
    dropped_by_exclude: list[tuple[Path, list[str]]] = []
    try:
        if run_config.paths.input_source == "digikam_db":
            assert db_copy is not None
            images_raw = read_images_from_digikam_db(
                db_copy,
                person_name,
                excluded_names=run_config.person.exclude,
                album_root_override=run_config.paths.digikam_album_root,
            )
        else:
            images_raw = read_images_from_folder(run_config.paths.input_dir, recursive=run_config.paths.recursive)
            if run_config.person.exclude:
                # The checking stage owns the face-tag logic, so folder mode needs its own
                # metadata-only pass here. Photo bytes are never kept on the records.
                images_raw, dropped_by_exclude = filter_excluded_persons(
                    images_raw,
                    run_config.person.exclude,
                    read_embedded_xmp=run_config.metadata.read_embedded_xmp,
                    read_xmp_sidecars=run_config.metadata.read_xmp_sidecars,
                )
                if dropped_by_exclude:
                    print(f"Excluded      : {len(dropped_by_exclude)} photos also showing an excluded person")
                    if args.dry_run:
                        for path, names in dropped_by_exclude:
                            print(f"  - {path} | {', '.join(names)}")
    except (FileNotFoundError, NotADirectoryError) as exc:
        print(f"Input error: {exc}", file=sys.stderr)
        return 1
    except (DigiKamDatabaseError, RuntimeError) as exc:
        print(f"Database error: {exc}", file=sys.stderr)
        return 1
    perf_steps.append(("Reading images", time.perf_counter() - read_t0))

    check_t0 = time.perf_counter()
    try:
        result = check_and_process_images(images_raw, run_config)
    except FileNotFoundError as exc:
        print(f"Model error: {exc}", file=sys.stderr)
        return 1
    perf_steps.append(("Checking images", time.perf_counter() - check_t0))

    print_summary(result, dry_run=args.dry_run)

    if run_config.metadata.save_report:
        report_file = write_report(result, run_config, dropped_by_exclude)
        print(f"Report saved to: {report_file}")

    if args.dry_run:
        print_performance_summary(perf_steps, startup_seconds + (time.perf_counter() - run_t0))
        return 0

    if not result.accepted:
        print("No accepted images remaining after filtering/QA; skipping video rendering.")
        print_performance_summary(perf_steps, startup_seconds + (time.perf_counter() - run_t0))
        return 0

    expected_duration = compute_total_video_duration(
        len(result.accepted),
        run_config.video.seconds_per_photo,
        run_config.video.transition,
        run_config.video.transition_seconds,
    )
    # Build the name once here so the printed path and the written file can never differ.
    out_path = resolve_unique_output_path(
        run_config.paths.output_dir / build_video_filename(person_name, expected_duration, len(result.accepted))
    )
    print(f"\nRendering {len(result.accepted)} images -> {out_path} ({expected_duration:.2f}s @ {run_config.video.fps} fps)...")
    render_timings: dict[str, float] = {}
    render_t0 = time.perf_counter()
    try:
        out_path = create_face_movie(result.accepted, run_config, output_path=out_path, timings=render_timings)
    except RuntimeError as exc:
        print(f"Video error: {exc}", file=sys.stderr)
        return 1

    if render_timings:
        preprocess_s = render_timings.get("layers", 0.0) + render_timings.get("canvas", 0.0)
        encode_s = render_timings.get("encode", 0.0)
        perf_steps.append(("Pre-processing of the images", preprocess_s))
        perf_steps.append(("Rendering face movie", encode_s))
    else:
        perf_steps.append(("Rendering face movie", time.perf_counter() - render_t0))

    print(f"Video saved to: {out_path}")
    print_performance_summary(perf_steps, startup_seconds + (time.perf_counter() - run_t0))
    return 0


def main(argv: list[str] | None = None) -> int:
    run_t0 = time.perf_counter()

    parser = build_arg_parser()
    args = parser.parse_args(argv)

    try:
        config = load_config(args.config)
    except (FileNotFoundError, ValueError) as exc:
        print(f"Configuration error: {exc}", file=sys.stderr)
        return 1

    if args.person is not None:
        config.person.name = " ".join(args.person.split())
    target_names = config.person.target_names()

    if args.exclude_person is not None:
        cleaned_exclude: list[str] = []
        seen_exclude: set[str] = set()
        for raw_name in args.exclude_person:
            item = " ".join(raw_name.split())
            if not item:
                print("Configuration error: --exclude-person needs a non-empty name.", file=sys.stderr)
                return 1
            if item.casefold() in seen_exclude:
                continue
            seen_exclude.add(item.casefold())
            cleaned_exclude.append(item)
        target_fold = {name.casefold() for name in target_names}
        if any(item.casefold() in target_fold for item in cleaned_exclude):
            print("Configuration error: --exclude-person must not name the target person.", file=sys.stderr)
            return 1
        config.person.exclude = cleaned_exclude or None
    if args.input_dir is not None:
        config.paths.input_dir = args.input_dir
    if args.output_dir is not None:
        config.paths.output_dir = args.output_dir
    if args.mode is not None:
        config.framing.mode = args.mode
    if args.min_face_size is not None:
        config.quality.min_face_size_px = args.min_face_size
    if args.check_visibility is not None:
        config.quality.check_visibility = args.check_visibility
    if args.cpu_workers is not None:
        if args.cpu_workers < 1:
            print("Configuration error: --cpu-workers must be at least 1.", file=sys.stderr)
            return 1
        config.performance.cpu_workers = args.cpu_workers
    if args.input_source is not None:
        config.paths.input_source = args.input_source
    if args.digikam_db is not None:
        config.paths.digikam_db_path = args.digikam_db

    if config.paths.input_source == "digikam_db" and config.paths.digikam_db_path is None:
        print(
            'Configuration error: paths.input_source = "digikam_db" needs paths.digikam_db_path (or --digikam-db) pointing at the digiKam SQLite database.',
            file=sys.stderr,
        )
        return 1

    startup_seconds = time.perf_counter() - run_t0

    if config.paths.input_source == "digikam_db":
        try:
            assert config.paths.digikam_db_path is not None
            validate_digikam_database(config.paths.digikam_db_path)
            temp_db_dir = default_temp_dir(args.config.resolve().parent)
            with temporary_digikam_database(config.paths.digikam_db_path, temp_db_dir) as db_copy:
                for idx, person_name in enumerate(target_names, start=1):
                    if len(target_names) > 1:
                        print(f"\n=== Queue [{idx}/{len(target_names)}]: {person_name} ===")
                    rc = _run_for_person(
                        config,
                        person_name,
                        args,
                        db_copy=db_copy,
                        startup_seconds=startup_seconds if idx == 1 else 0.0,
                    )
                    if rc != 0:
                        return rc
        except (DigiKamDatabaseError, RuntimeError) as exc:
            print(f"Database error: {exc}", file=sys.stderr)
            return 1
        return 0

    for idx, person_name in enumerate(target_names, start=1):
        if len(target_names) > 1:
            print(f"\n=== Queue [{idx}/{len(target_names)}]: {person_name} ===")
        rc = _run_for_person(
            config,
            person_name,
            args,
            startup_seconds=startup_seconds if idx == 1 else 0.0,
        )
        if rc != 0:
            return rc
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
