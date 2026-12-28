# Plan: Clean up unused files, dead code, options, and German text

## Goal
Tidy up the repository by removing obsolete root scripts, dead code, and unused configuration options, renaming `face_margin` to `focus_on_face` with a concise and accurate explanation, removing `max_images_per_same_quarter_rule` so quarter sampling is always random, and translating German comments/text in `config.toml` and `README.md` to English (leaving all other existing Markdown files untouched).

## Steps
1. **Delete unused root-level scripts**
   - Remove `check_moviepy.py`, `check_moviepy_fx.py`, `inspect_metadata.py`, and `reproduction.py`.
   - Note that `omitted_images.log` is not present in the repo (ignored by `*.log` in `.gitignore`).
2. **Remove dead code and obsolete options in `src/`**
   - `src/face_movie/pydantic_models/pydantic_models.py`: remove unused `FaceRegion`, `QualityConfig.max_images_per_same_quarter_rule`, and `TimelineConfig.tick_mode`; rename `AlignmentConfig.face_margin` to `focus_on_face` with a concise description.
   - `src/face_movie/read_images/metadata.py`: remove unused `RDF_NS`.
   - `src/face_movie/generate_video/timeline.py`: remove unused `_YEAR_LABEL_STEPS`, `_MONTH_LABEL_STEPS`, `_tick_subdivisions()`, `_major_tick_xs()`, `_minor_tick_xs()`, `_label_placements()`, `self.tick_thick`, and `self.tick_subdivisions`.
   - `src/face_movie/check_images/check_images.py`: remove `rule` parameter and `"equal"` branch from `apply_quarter_limit()` (always sample randomly), drop unused `Literal` import, and use `config.alignment.focus_on_face`.
   - `src/face_movie/generate_video/framing.py`: rename `face_margin` to `focus_on_face` and invert the divisor to `1.0 + 0.5 * (1.0 - focus_on_face)` so higher values zoom closer onto the face as the name implies.
   - `src/face_movie/generate_video/layers.py`: pass `focus_on_face=config.alignment.focus_on_face`.
3. **Update `config.toml` and `README.md`**
   - Remove `max_images_per_same_quarter_rule` and `tick_mode` from `config.toml`.
   - Rename `face_margin` to `focus_on_face` with a clear 1–2 sentence English comment.
   - Translate all German comments in `config.toml` to English and fix minor typos.
   - Replace `"Max Mustermann"` with `"Jennifer Aniston"` in `README.md`.
   - Do not modify any other existing `.md` files.
4. **Update tests**
   - Update `tests/test_framing_and_qa.py` for `focus_on_face` and the simplified random-only `apply_quarter_limit()`.
   - Update `tests/test_timeline.py` to stop asserting on the removed `tick_subdivisions` attribute.
5. **Verify**
   - Run static syntax compilation (`python -m compileall src tests`) and grep checks to verify no leftover references or German text remain in `config.toml`, `src/`, or `README.md`.
   - Run `uv run pytest` / `uv run ruff check` if available in the environment; otherwise report that the sandbox cannot create a fresh venv offline.
