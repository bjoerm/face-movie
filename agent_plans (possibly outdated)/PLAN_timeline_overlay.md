# PLAN: Timeline overlay at the bottom edge of the video

## 1. Analysis of the existing code

- `main.py` runs: source read -> `check_and_process_images()` -> `create_face_movie(result.accepted, config, output_path=...)`.
- The capture date is resolved exactly once, inside the checking stage
  (`check_images.py` step 3: EXIF/XMP first, `ImageRaw.db_creation_date` as last resort) and stored on
  `ImageRefined.creation_date`. Photos without any timestamp are excluded
  (`missing_timestamp_data`), so every accepted image carries a valid `datetime`.
- `generate_video.create_face_movie()` sorts the accepted images chronologically
  (`sort_images_chronologically`), pre-renders one RGB frame per photo into `aligned_frames`, and
  `make_frame(t)` picks/blends those frames. `make_frame` is the only per-frame code path.
- Config lives in `pydantic_models.pydantic_models.py` as one `ConfigDict(extra="forbid")` model per
  TOML section, collected in `FaceMovieConfig`.

=> The timeline needs **no** new metadata reading: `sorted_images[i].creation_date` is the single
   source, and it stays index-aligned with `aligned_frames[i]`.

## 2. Approach

New module `src/face_movie/generate_video/timeline.py` with a `TimelineOverlay` class:

1. **Scale** - axis domain is `[Jan 1 of oldest year, Jan 1 of (newest year + 1))`, so every calendar
   year (also empty ones) takes exactly the same width and year labels are equidistant.
   A single-year span switches to a month scale (12 equal month intervals) which covers the
   "span below one year" requirement.
2. **Positions** - `x = axis_x0 + (date - axis_start) / span_seconds * axis_width`; purely date-driven,
   independent of photo count.
3. **Static layer cached once** - band background, axis line, major/minor ticks and labels are rendered
   into a band-sized RGB array plus an alpha array in `__init__`. Per frame only a small alpha blend
   plus the progress bar and the marker are drawn.
4. **Label/tick density** - label step is derived from the available pixel width and the measured text
   width, snapped to a nice-number ladder (1, 2, 5, 10, ... years / 1, 2, 3, 4, 6, 12 months), so labels
   never overlap. Labels are centred in their interval and clamped to the axis, so nothing is cut off.
   Minor ticks are chosen by available space: month ticks, else quarter ticks, else none.
5. **Smooth movement** - during a crossfade the position is linearly interpolated between the two
   photos' date positions; during a photo hold it stays on that photo's date position.
6. **Geometry** - all sizes in output pixels, `0` means "derive from the video size", so 640x360 and
   1920x1600 both look right without config changes.

## 3. Steps

1. `pydantic_models.py`: add `TimelineConfig` (hex colour validator, `tick_mode` literal, px sizes)
   and the `timeline` field on `FaceMovieConfig`.
2. `generate_video/timeline.py`: implement `TimelineOverlay` (scale, geometry, ticks/labels, cached
   static layer, `positions()`, `apply()`).
3. `generate_video/generate_video.py`: build the overlay from `sorted_images` dates, feed
   `make_frame` with the interpolated position; when `timeline.enabled = false` the code path is
   byte-identical to before.
4. `config.toml`: new `[timeline]` section with commented defaults.
5. `tests/test_timeline.py`: date-proportional positions incl. empty years, label non-overlap/clipping,
   single-year month scale, same-day photos, overlay compositing.
6. `DECISIONS.md`: record the axis-domain and caching decisions.
