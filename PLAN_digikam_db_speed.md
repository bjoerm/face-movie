# Plan: Speed up the `input_source = "digikam_db"` variant

Goal: find the real bottlenecks in the `digikam_db` pipeline, decide between
**(A)** fixing the existing bottlenecks and **(B)** taking the check inputs (image size,
face-region size, ...) straight from the digiKam database so that not every photo has to be
read into memory, then implement the chosen route.

All numbers below were measured on the real library (6224 supported photo records,
`cpu_workers = 15`) with the throwaway harnesses in [`temp/`](./temp).

---

## 0. Measured baseline

### Stage timings

| Stage | Time |
|---|---|
| `temporary_digikam_database()` copy (89 MB, SQLite backup API) | 1.1 – 2.4 s |
| `read_images_from_digikam_db()` query + path resolution | 0.42 – 0.95 s |
| Unsupported files skipped (RAW/video) | 1534 records, no cost |
| **Checking stage (total)** | **549.7 s** (632.6 s in an earlier run) |
| Accepted at the end | 84 |

The SQL side is negligible (already proven in
[`RESULTS_SQLLITE_READ_CHECK.md`](./RESULTS_SQLLITE_READ_CHECK.md)). Everything is in the checking stage.

### Exclusion histogram (6224 records)

| reason | count |
|---|---|
| `max_images_per_same_year_reached` | 3916 |
| `similar_image` | 777 |
| `visibility_failed` | 572 |
| `landmarks_not_found` | 431 |
| `upscale_exceeded` | 345 |
| `face_too_small` | 74 |
| `ambiguous_person_region` | 25 |

### Per-step cost (single-process sample, 120 images)

| step | calls | total | avg |
|---|---|---|---|
| `ImageRaw.load_bytes` | 181 | 15.0 s | 82 ms |
| `decode_upright_rgb` | 120 | 13.8 – 17.7 s | 115 – 147 ms |
| `compute_image_fingerprint` | 65 | 2.4 s | 37 ms |
| `detect_in_region` (MediaPipe) | 120 | 1.7 – 1.9 s | ~15 ms |
| `collect_face_regions` | 120 | 0.36 s | 3 ms |
| `find_xmp_sidecar` | 120 | 0.33 s | |
| `compute_face_blur_score` | 120 | 0.32 s | 3 ms |
| `extract_embedded_xmp` | 120 | ~0 s | |

**MediaPipe is not the bottleneck.** File I/O plus the PIL decode is.

### Parent-process decomposition (the key finding)

| phase | calls | total |
|---|---|---|
| `_run_stage_checks` (worker pool) | 1 | 328.7 s |
| **`ImageRaw.load_bytes` in the parent** | **4000** | **216.0 s** |
| `compute_fingerprint_similarity` | 52 593 | 0.6 s |
| `ImageRefined.__init__` | 4000 | 0.17 s |
| `apply_yearly_limit` | 1 | 0.06 s |

4000 records survive the per-image stage, so the parent reads **all 4000 files a second time**
and keeps all their bytes inside `ImageRefined` — after which `apply_yearly_limit` throws 3916 of
them away. That is ~40 % of the stage wall time plus a multi-GB memory hold, and it contradicts
the intent recorded in `DECISIONS.md` Id 4 ("every photo file is read exactly once").

### Decode-path micro-benchmark (40 real photos, 7.41 MB avg)

| operation | avg |
|---|---|
| `path.read_bytes()` | 72.8 ms |
| `Image.open` + `load()` | 59.0 ms |
| `np.asarray` | 23.5 ms |
| `ImageOps.exif_transpose` | 19.0 ms |
| `.convert("RGB")` | 11.3 ms |
| `getexif()` | ~0 ms |
| current chain (`open`+`load`+`transpose`+`convert`+`asarray`) | ~112 ms |
| fast path (skip transpose when orientation ∈ {0,1}, skip convert when already RGB) | ~36 ms |

`draft("RGB", (1024,1024))` (49 ms) and `draft("L", (64,64))` + `thumbnail` (39.8 ms) are cheaper
but **lossy**, so they may only ever be used for the fingerprint, never for landmarks or blur.

---

## 1. Evaluation: fix it (A) or read the checks from the database (B)?

**Decision: (A).** Option B stays rejected as a *filter*; the database only offers a pre-filter
that never fires on this library.

Evidence for keeping B rejected:

- `ImageInformation.width/height` are never NULL, but `min(width, height) < min_face_size_px`
  matches **0** of the 7753 images. The exact DB pre-filter buys nothing here.
- `tagRegion` boxes with `min(w, h) < 75` match 75 images — almost exactly the 74
  `face_too_small` exclusions — but only because those files have no XMP region overriding the
  DB box, and deciding *that* requires opening the file. Using the DB box would change which
  photos are accepted (XMP wins over the database, see `DECISIONS.md` Id 4).
- The dominant exclusions are not database-derivable: `max_images_per_same_year_reached` (3916)
  and `similar_image` (777) are order-dependent, `visibility_failed` (572),
  `landmarks_not_found` (431) and `upscale_exceeded` (345) need decoded pixels.
- The DB `orientation` column is unreliable (`0` for 1148 rows, one bogus `65536`), so it cannot
  replace EXIF orientation.

Where the measured cost actually is:

1. **216 s** — the parent's second `load_bytes()` for 4000 candidates, 3916 of which are
   discarded afterwards. Pure waste, no acceptance change.
2. **~150 s CPU** — `decode_upright_rgb` doing two full-resolution copies that are usually
   unnecessary (orientation 1, mode already RGB).
3. **~148 s CPU** — `compute_image_fingerprint` on all 4000 candidates (only needed while
   `skip_similar_images` is on).
4. Small: `compute_face_blur_score` runs unconditionally although `check_blur = false`.

---

## 2. Implementation steps

- [x] **1. Defer the byte attach until after the order-dependent filters.**
  Build `ImageRefined` without bytes for every candidate, run the near-duplicate filter and
  `apply_yearly_limit` on those path-only records, then read the bytes once for the finally
  kept set only. `ImageRefined.image` becomes `bytes | None` with a `load_bytes()` helper
  (mirroring `ImageRaw`), and the renderer reads through it.
  Expected: −216 s wall, −multi-GB memory, and the "read exactly once" promise of Id 4 restored.
  Files: [`pydantic_models.py`](./src/face_movie/pydantic_models/pydantic_models.py),
  [`check_images.py`](./src/face_movie/check_images/check_images.py),
  [`generate_video.py`](./src/face_movie/generate_video/generate_video.py).

- [x] **2. Decode fast path in `decode_upright_rgb`.**
  Skip `ImageOps.exif_transpose` when orientation ∈ {0, 1} (it copies even for orientation 1)
  and skip `.convert("RGB")` when the mode is already RGB. Exact, no acceptance change.
  Expected: ~30 % of the decode cost.

- [x] **3. Compute `compute_face_blur_score` only when `check_blur` is true.**
  `qa_details["blur_score"]` becomes `null` when it was not measured.

- [x] **4. Compute the near-duplicate fingerprint only when `skip_similar_images` is true.**
  Exact same behaviour for the current config, saves ~148 s CPU for configs that disable it.
  (A `draft()`-based cheap fingerprint was *not* adopted: it changes the similarity values.)

- [x] **5. Re-measure** with [`temp/bench_parent.py`](./temp/bench_parent.py) and
  [`temp/bench_stage.py`](./temp/bench_stage.py); record the after-numbers in section 3.

- [x] **6. Tests + lint**, then append decision Id 5 to [`DECISIONS.md`](./DECISIONS.md).

---

## 3. Result (filled in while implementing)

All four steps are implemented. Acceptance is **bit-identical** to the baseline: 84 accepted
and the same exclusion histogram (`max_images_per_same_year_reached` 3916, `similar_image` 777,
`visibility_failed` 572, `landmarks_not_found` 431, `upscale_exceeded` 345,
`face_too_small` 74, `ambiguous_person_region` 25).

### Checking stage, before → after

| phase | before | after |
|---|---|---|
| total checking stage | 549.7 s | **326.6 s** (387.9 s in the first after-run; the worker phase varies ±15 % between runs) |
| `_run_stage_checks` (worker pool) | 328.7 s | 320.7 s |
| parent `load_bytes` | **4000 calls, 216.0 s** | `ImageRefined.load_bytes` **84 calls, 4.3 s** |
| `apply_yearly_limit` | 0.06 s | 0.02 s |
| `ImageRefined` built | 4000 | 4000 (byte-free), bytes attached for 84 |

The 216 s of second reads is the whole measured win; the worker phase itself barely moved
(−8 s from the decode fast path and the skipped blur score), and the remaining ~320 s is
genuinely one read plus one decode of every photo, spread over 15 processes.

### What was done

1. **Deferred byte attach** — `ImageRefined.image` is now `bytes | None` with a
   `load_bytes()` helper mirroring `ImageRaw`. Candidates are built byte-free, the near-duplicate
   filter and `apply_yearly_limit` run on them, and only the finally kept images (84 of 6224)
   have their bytes read. The ~4000 candidate byte buffers are no longer held at once, and
   `DECISIONS.md` Id 4's promise of "every photo file read exactly once" now actually holds.
   [`generate_video.py`](./src/face_movie/generate_video/generate_video.py) reads through
   `img.load_bytes()`.
2. **Decode fast path** — `decode_upright_rgb` skips `ImageOps.exif_transpose` when
   orientation ∈ {0, 1} and skips `.convert("RGB")` when the mode is already RGB.
3. **Blur score** — `compute_face_blur_score` runs only when `check_blur` is true;
   `qa_details["blur_score"]` is `null` when it was not measured.
4. **Fingerprint** — `compute_image_fingerprint` runs only when `skip_similar_images` is true.
   The `draft()`-based cheap fingerprint was **not** adopted: it changes the similarity values.

### Option B, final verdict

Rejected as a filter, unchanged from `DECISIONS.md` Id 4, and now backed by measurements:
the exact DB pre-filter `min(ImageInformation.width, height) < min_face_size_px` matches
**0** of 7753 images, and the `tagRegion`-based estimate would change which photos are accepted
because XMP regions win over the database. The DB `orientation` column is unreliable
(`0` for 1148 rows, one `65536`), so it cannot replace EXIF orientation either.

### Remaining cost (not addressed)

The worker phase is now one `read_bytes` (~73 ms) + one decode (~36 ms fast path) +
fingerprint (~37 ms) + MediaPipe (~15 ms) + XMP (~3 ms) per photo. MediaPipe is not the
bottleneck; file I/O is. Further gains would need lossy pre-decodes, which would change
acceptance, so they were left out.

### Tests

[`tests/test_lazy_byte_attach.py`](./tests/test_lazy_byte_attach.py) — the yearly limit must not
read the discarded candidates a second time, and `blur_score` is only measured when
`check_blur` is on. `uv run ruff check src tests` clean, `uv run pytest -q` → 51 passed.

The benchmark harnesses in [`temp/`](./temp) are kept (gitignored) so the numbers can be
re-measured.

