# face-movie

Generates an MP4 video from a photo collection while keeping a selected person's face aligned, centered, and consistently sized across all frames. Person selection relies on **digiKam face regions** (MWG-RS / Microsoft Photo XMP), and all processing runs locally.

![Face-Movie Demo (Jennifer Aniston)](assets/jennifer_aniston_demo.gif)

## Installation & Quick Start

Requires Python >= 3.12 and [uv](https://docs.astral.sh/uv/).

```bash
uv sync --all-extras
```

Download the local MediaPipe face landmark model once to `models/face_landmarker.task`:

```bash
mkdir -p models
curl -L -o models/face_landmarker.task https://storage.googleapis.com/mediapipe-models/face_landmarker/face_landmarker/float16/1/face_landmarker.task
```

Place your photos into `input/`, adjust `config.toml` OR point `config.toml` to your DigiKam Database (it reads only), and run:

```bash
uv run face-movie             # Render the MP4 into output/ and write output/report.json
uv run face-movie --dry-run   # Inspect metadata, regions, and QA without rendering video
```

Individual options can be overridden via CLI flags (e.g., `uv run face-movie --person "Jennifer Aniston" --mode face_crop`).

## Configuration & Prerequisites

- All configuration options are documented inline in [`config.toml`](config.toml). 

## Tests

```bash
uv run pytest
```
