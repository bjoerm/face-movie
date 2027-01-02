# Plan: Unique Output Filename

## Goal
When a generated output video file already exists, append `-1`, `-2`, ... before the file extension instead of overwriting it.

## Changes
1. `src/face_movie/generate_video/generate_video.py`
   - Add `resolve_unique_output_path(path: Path) -> Path`: returns `path` if it does not exist, otherwise tries `<stem>-1<suffix>`, `<stem>-2<suffix>`, ... until finding an unused path.
   - Use it in `create_face_movie()` when `output_path` is not explicitly provided.
   - Guard `build_video_filename` call in `create_face_movie()` if `config.person.name` happens to be a list (take first entry).
2. `src/face_movie/main.py`
   - Wrap the derived `out_path` with `resolve_unique_output_path(...)` so the printed path and the written file always match and never overwrite an existing file.
3. `tests/test_unique_filename.py`
   - Test non-existing path returned unchanged, first collision becomes `-1`, second collision becomes `-2`, and gaps are filled cleanly.

## Verification
- `uv run pytest tests/test_unique_filename.py`
- `uv run ruff check src/face_movie/generate_video/generate_video.py src/face_movie/main.py tests/test_unique_filename.py`
