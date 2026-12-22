# Plan: derive the output file name (`YYYYMMDD - <first name> (<x>sec) Face Movie.mp4`)

Task from [`NEXT_STEPS_202612.md`](./NEXT_STEPS_202612.md): the rendered video is currently always
called `face_movie.mp4`. It should instead be named

```text
YYYYMMDD - <first name of the person> (<x>sec) Face Movie.mp4
```

with `x` the length of the video in whole seconds (75 s -> `75sec`), e.g.
`20261221 - Jennifer (88sec) Face Movie.mp4`.

---

## 1. Decisions to make up front

| Question | Choice | Why |
| --- | --- | --- |
| Which date is `YYYYMMDD`? | The **run date** (`date.today()` at render time) | A face movie spans many years, so no photo date describes it. The manually renamed files in `output/` already use the run date. |
| What is "the first name"? | The **first whitespace-separated token** of `person.name` (`"Jennifer Aniston"` -> `Jennifer`) | digiKam face tags are stored as `Firstname Lastname`; the given name is the first token. Single-token tags fall back to that token. |
| How do we know `x` before encoding? | `compute_total_video_duration()` already runs before rendering in `main.py`, and `create_face_movie()` computes the identical value internally | No ffprobe pass over the finished file is needed. |
| What happens to `paths.output_video`? | Replaced by `paths.output_dir` (default `./output`) | A fixed file path and a derived file name contradict each other; keeping both would silently ignore the configured name. The directory is the only part the user can still control. |
| File-system safety | Strip `<> " / \ | ? *` and control characters, trim trailing dots/spaces | Windows forbids those in file names; person names can contain umlauts (allowed) or punctuation (not). |

## 2. Steps

1. `src/face_movie/pydantic_models/pydantic_models.py`
   - `PathsConfig.output_video: Path` -> `PathsConfig.output_dir: Path = Path("./output")`.
2. `src/face_movie/generate_video/generate_video.py`
   - Add `build_video_filename(person_name, duration_seconds, run_date=None)` plus the small
     `first_name()` / `_sanitize_file_component()` helpers.
   - `create_face_movie()` uses `output_path` when given, otherwise
     `config.paths.output_dir / build_video_filename(...)`. The target is resolved *after*
     `total_duration` is known.
3. `src/face_movie/main.py`
   - Resolve `paths.output_dir` against the config file's parent.
   - `--output-video` -> `--output-dir`.
   - Build the file name once from `expected_duration` and pass it as `output_path=`, so the
     printed path and the written file can never differ (also across midnight).
4. `config.toml` - `output_video = "./output/face_movie.mp4"` -> `output_dir = "./output"` with an
   English comment describing the naming scheme.
5. Tests
   - Mechanical rename of `output_video=tmp_path / "..."` -> `output_dir=tmp_path` in the existing
     test configs.
   - New focused tests: exact expected name, second rounding, first-name extraction,
     sanitising of illegal characters, and an integration check that a render without an explicit
     `output_path` lands in `output_dir` under the generated name.
6. Docs: `README.md`, `DECISIONS.md` (ADR entry), and mark the task done in
   `NEXT_STEPS_202612.md`.

## 3. Validation

`uv run ruff check` and `uv run pytest`, plus a real run on `tests/sample_images` with
`name = "Jennifer Aniston"` to see the produced file name.
