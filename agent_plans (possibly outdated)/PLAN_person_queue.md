# Plan: Person Name Queue

## Goal
Allow `[person] name` in `config.toml` to be either a single string (`"Jennifer Aniston"`) or a list of strings (`["Jennifer Aniston", "Matt LeBlanc"]`). When multiple names are provided, run the pipeline consecutively for each person.

## Changes
1. `src/face_movie/pydantic_models/pydantic_models.py`
   - Widen `PersonConfig.name` from `str` to `str | list[str]`.
   - Validate non-empty strings, collapse whitespace, reject empty lists `[]`, and deduplicate list entries case-insensitively.
   - Update `exclude_must_not_contain_name` to check against all target names.
   - Add `target_names(self) -> list[str]` helper returning a list of target names regardless of whether `name` was a string or a list.
2. `src/face_movie/main.py`
   - Refactor single-person execution into `_run_for_person(...)` receiving a single-person `FaceMovieConfig` (where `person.name` is always a `str`).
   - Loop over `config.person.target_names()` in `main()`. Print a `[i/N]` queue banner when multiple names are configured.
   - Reuse the validated digiKam temp DB copy across the queue when `input_source == "digikam_db"`.
   - Update `--exclude-person` CLI validation to check against all target names.
3. `config.toml`
   - Document that `name` can be a string or a list of strings.
4. `tests/test_person_queue.py`
   - Test `PersonConfig` validation for string, list, whitespace/dedup, empty list, empty element, and conflict with `exclude`.
   - Test `main()` running consecutively for multiple names in folder mode (using `tests/sample_images` with `--dry-run`).

## Verification
- `uv run pytest tests/test_person_queue.py`
- `uv run ruff check src/face_movie/pydantic_models/pydantic_models.py src/face_movie/main.py tests/test_person_queue.py`
