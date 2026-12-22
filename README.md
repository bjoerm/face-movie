# face-movie

Generates an MP4 video from a photo collection while keeping a selected person's face aligned, centered, and consistently sized across all frames. Person selection relies on **digiKam face regions** (MWG-RS / Microsoft Photo XMP), and all processing runs locally.

![Face-Movie Demo (Jennifer Aniston)](assets/jennifer_aniston_demo.gif)

## Installation & Quick Start

Requires Python >= 3.11 and [uv](https://docs.astral.sh/uv/).

```bash
uv sync --all-extras
```

Download the local MediaPipe face landmark model once to `models/face_landmarker.task`:

```bash
mkdir -p models
curl -L -o models/face_landmarker.task https://storage.googleapis.com/mediapipe-models/face_landmarker/face_landmarker/float16/1/face_landmarker.task
```

Place your photos into `input/`, adjust `config.toml`, and run:

```bash
uv run face-movie --dry-run   # Inspect metadata, regions, and QA without rendering video
uv run face-movie             # Render the MP4 into output/ and write output/report.json
```

Individual options can be overridden via CLI flags (e.g., `uv run face-movie --person "Max Mustermann" --mode face_crop`).

## Configuration & Prerequisites

- All configuration options are documented inline in [`config.toml`](config.toml). The `[framing]` section controls the canvas: previous photos stay on the canvas behind the current one (`stack_previous_photos`, `background_dim`) and each photo gets a white frame (`photo_border_width`, `0` disables it).
- **Performance:** The `[performance]` section controls how many worker processes the CPU-bound `[alignment]`/QA stage (`Checking images`) uses. `cpu_workers = "auto"` (the default) spreads the work over all CPU cores but one; set a number such as `4` to limit it, or `1` to run single-threaded. The CLI flag `--cpu-workers` overrides the setting. The source stage (`Reading images` / `Reading digiKam DB images`) only resolves file paths and does not load photo bytes, so each photo file is read once, inside the checking stage. In `digikam_db` mode the photos to check are additionally sampled per calendar quarter (see `max_images_per_same_quarter`), so photos the cap would discard anyway are never opened at all; `report.json` and the summary show how many photos were checked and how many were skipped by sampling.
- **Photo source:** `paths.input_source = "folder"` (the default) reads `input_dir`. `paths.input_source = "digikam_db"` with `paths.digikam_db_path` pointing at `digikam4.db` instead queries the digiKam SQLite database for the person tag and reads the photos straight from the location stored in the database - no copying into `input/` needed. The database is first copied to `digikam_db_temp/` (deleted again afterwards), so a concurrently running digiKam is never locked. `paths.digikam_album_root` optionally overrides the album root folder. RAW files (`.arw`, `.nef`, `.dng`, ...) and videos stored in the database are skipped.
- **digiKam metadata:** Photos must include a stored face region (embedded XMP or `.jpg.xmp`/`.xmp` sidecar) and a capture timestamp (EXIF/XMP). Set `[person].name` to the exact person name without any `People/` prefix. In `digikam_db` mode the database's own `tagRegion` box and `creationDate` are used as a fallback when the photo carries neither.
- **Output & report:** The rendered MP4 is written into `paths.output_dir` (default `./output`) under the generated name `<YYYYMMDD> - <first name> (<x>sec) Face Movie.mp4`, e.g. `20261221 - Jennifer (9sec) Face Movie.mp4`. The date is the run date, the name is the given name from `[person].name`, and `<x>` is the video length in whole seconds. Alongside it, `output/report.json` records every accepted photo and the exact exclusion reason for skipped photos (e.g., `person_not_found`, `face_too_small`, `upscale_exceeded`, `similar_image`, `missing_timestamp_data`, `max_images_per_same_quarter_reached`).

## Tests

```bash
uv run pytest
```
