# Plan: Performance Summary & Updated Output Filename

## Goals
1. Update the generated output video filename format from:
   `<YYYYMMDD> - <first name> (<x>sec) Face Movie.mp4`
   to:
   `<YYYYMMDD> - <first name> (<x>sec, <n>pics) - Face Movie.mp4`
   (e.g. `20261224 - Jennifer (50sec, 354pics) - Face Movie.mp4`).
2. Print a performance summary at the end of the CLI run showing how long each pipeline step took and the total runtime:
   ```
   --- Performance Summary ---
     * Start up (0 sec)
     * Reading images (1 sec)
     * Checking images (78 sec)
     * Pre-processing of the images (43 sec)
     * Rendering face movie (54 sec)
     * === Total: 2min, 56 sec ===
   ```

## Approach & Steps
1. **Update `build_video_filename()`** in `src/face_movie/generate_video/generate_video.py`:
   - Add `num_images: int` parameter (clamped to `>= 0`).
   - Return `f"{' - '.join(parts)} ({seconds}sec, {count}pics) - Face Movie.mp4"`.
   - Update both call sites:
     - `create_face_movie()` in `src/face_movie/generate_video/generate_video.py` (passing `len(aligned_frames)`).
     - `main()` in `src/face_movie/main.py` (passing `len(result.accepted)`).
2. **Add performance timing & summary**:
   - In `create_face_movie()`, add an optional `timings: dict[str, float] | None = None` parameter (default `None` so existing callers and the return type `Path | None` remain unchanged). Populate `timings["layers"]`, `timings["canvas"]`, and `timings["encode"]`.
   - In `src/face_movie/main.py`:
     - Add `_format_duration(seconds: float, *, use_minutes: bool = False) -> str` and `print_performance_summary(steps: list[tuple[str, float]], total_seconds: float) -> None`.
     - Measure wall-clock times with `time.perf_counter()` for:
       - `Start up` (start of `main()` through config loading and CLI overrides)
       - `Reading images` (folder scan + optional exclude pass, or digiKam DB validate/copy/query)
       - `Checking images` (`check_and_process_images`)
       - `Pre-processing of the images` (`layers + canvas` from `render_timings`)
       - `Rendering face movie` (`encode` from `render_timings`)
       - `Total` (start of `main()` to end of run)
     - Print the performance summary at the end of `main()` (including dry runs and runs with zero accepted images, showing the steps that actually executed).
3. **Update & add tests**:
   - Update `test_generated_video_filename` in `tests/test_framing_and_qa.py`.
   - Update `test_rendered_video_uses_generated_file_name` in `tests/test_integration.py`.
   - Add unit tests for `_format_duration` and `print_performance_summary` in `tests/test_framing_and_qa.py`.
   - Run `uv run pytest` and `uv run ruff check` to verify.
