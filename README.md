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
uv run face-movie             # Render output/face_movie.mp4 and write output/report.json
```

Individual options can be overridden via CLI flags (e.g., `uv run face-movie --person "Max Mustermann" --mode face_crop`).

## Configuration & Prerequisites

- All configuration options are documented inline in [`config.toml`](config.toml). The `[framing]` section controls the canvas: previous photos stay on the canvas behind the current one (`stack_previous_photos`, `background_dim`) and each photo gets a white frame (`photo_border_width`, `0` disables it).
- **Performance:** The `[performance]` section controls how many worker processes the CPU-bound `[alignment]`/QA stage (`Checking images`) uses. `cpu_workers = "auto"` (the default) spreads the work over all CPU cores but one; set a number such as `4` to limit it, or `1` to run single-threaded. The CLI flag `--cpu-workers` overrides the setting.
- **digiKam metadata:** Photos must include a stored face region (embedded XMP or `.jpg.xmp`/`.xmp` sidecar) and a capture timestamp (EXIF/XMP). Set `[person].name` to the exact person name without any `People/` prefix.
- **Output & report:** Alongside the rendered MP4, `output/report.json` records every accepted photo and the exact exclusion reason for skipped photos (e.g., `person_not_found`, `face_too_small`, `upscale_exceeded`, `similar_image`, `missing_timestamp_data`, `max_images_per_same_year_reached`).

## Tests

```bash
uv run pytest
```
