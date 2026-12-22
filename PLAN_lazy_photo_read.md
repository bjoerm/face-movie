# Implementation Plan: Read every photo exactly once

## 1. Evaluation: fix the double read (A) or pre-filter from the database (B)?

Measured on the real library (6220 candidate photos, ~13 GB, 15 worker processes):

| stage | wall time | what it costs |
| --- | --- | --- |
| SQL query | 0.09 s | negligible |
| "Reading digiKam DB images" | 6:41 | reads all 6220 files into RAM |
| "Checking images" | 5:26 | reads the same 6220 files **again** |

### Option A - make the reading stage path-only (lazy)

The reading stage exists only to produce `ImageRaw` records. The checking stage already
re-reads each file inside its own worker process, so the first read is pure waste: it
doubles the I/O and additionally holds the whole library in memory.
Making the source stages path-only removes ~6:41 of the ~12:07 total and the memory blow-up.

### Option B - use digiKam DB fields to filter before reading

The database does carry usable numbers (`ImageInformation.width/height/rating/orientation`,
`ImageTagProperties` `tagRegion` rect in absolute pixels), so in principle `face_too_small`
could be decided without opening the file. It cannot, for two hard reasons:

1. **The database region is only a fallback.** XMP regions (embedded or sidecar) win, so a
   small database box does not imply a small effective face region - and deciding which
   source applies requires opening the file (embedded XMP lives inside the JPEG).
2. **The dominant exclusions are not derivable from the database at all.** In the measured
   run the exclusions were `max_images_per_same_year_reached` 3914, `similar_image` 777,
   `visibility_failed` 571, `landmarks_not_found` 430, `upscale_exceeded` 345. All of them
   need decoded pixels (MediaPipe landmarks, fingerprints) or are order-dependent filters
   that run after checking. The database-derivable ones (`face_too_small` 74,
   `ambiguous_person_region` 25) are 1.6 % of the library.

Estimating `upscale_exceeded` from the database box width instead of the measured
inter-ocular distance would change which images are accepted, which the project must not do.

### Decision

**A.** Implement the lazy single read. B is rejected as a filtering mechanism; the
database-side filters that are already exact (`status = 1`, `category = 1`, unsupported
RAW/video suffixes, and now "file exists on disk") stay in the source stage.

Residual cost accepted: images that pass all checks are read once in the worker and once
again in the parent when their bytes are attached to `ImageRefined` (84 of 6220 in the
measured run, ~1.3 %). Shipping candidate bytes back through the pool instead would pickle
~3 GB across the process boundary.

## 2. Steps

- [x] 1. `ImageRaw.image` becomes optional and gains `load_bytes()` (read-once-on-demand).
- [x] 2. `read_images/digikam_db.py`: drop the eager byte loading, return path-only records,
      add an exact "file exists" pre-filter, remove the `workers` parameter.
- [x] 3. `check_images/check_images.py`: become the single reader (`load_bytes()` in
      `_check_single_image`); attach bytes to `ImageRefined` only for accepted images.
- [x] 4. `read_images/read_images.py`: folder mode stops loading bytes as well.
- [x] 5. `main.py`: drop the `workers` argument from the database call.
- [x] 6. Tests: source stages load no bytes; checking stage accepts path-only records;
      unreadable file yields `decode_error`.
- [x] 7. Docs: `README.md` performance note, `DECISIONS.md` supersede entry.
- [x] 8. Validate: `ruff check src tests`, `pytest -q`.

## 3. Result

- `ruff check src tests` -> all checks passed.
- `pytest -q` -> 49 passed (47 before, plus the two new checking-stage tests and the
  replaced parallel-loading test).
- New tests in `tests/test_digikam_db.py`:
  `test_read_images_does_not_load_photo_bytes`,
  `test_read_images_skips_missing_files`,
  `test_checking_stage_reads_path_only_records`,
  `test_checking_stage_reports_missing_file`.
- Not measured: a fresh real `--dry-run` in digiKam DB mode. The expected effect follows
  from the code (the reading stage no longer opens any photo file), but the wall time
  was not re-measured in this session.

## 4. Optional follow-up (not implemented)

An exact database pre-filter is possible from `ImageInformation.width/height` only:
`min(width, height) < min_face_size_px` proves `face_too_small`, and
`target_eye_px / min(width, height)` lower-bounds the upscale factor. Measured benefit
on this library: 74 of 6220 images (1.2 %), so it was left out.

A `region_source` preference option (`"xmp"` | `"digikam_db"`) would be the clean way to
make the database region authoritative instead of a fallback; it changes which photos are
accepted, so it needs an explicit config switch and is not part of this change.
