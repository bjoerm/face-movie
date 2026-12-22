# Plan: quarter-based sampling for `input_source = "digikam_db"`

Goal: stop reading and checking every photo of a person. When a per-quarter cap is configured,
derive the quarter span from the person's first/last capture dates (already in the database),
sample only `max_images_per_same_quarter` photos per quarter, and check just those.

Related tasks from the request:

- rename `max_images_per_same_year` -> `max_images_per_same_quarter` (and its `_rule` option),
- add `pick_high_rated_images` (bool, default `true`).

---

## 0. Why this is the right lever

Measured baseline in [`PLAN_digikam_db_speed.md`](./PLAN_digikam_db_speed.md): 6224 supported
records, 84 finally accepted, and the biggest exclusion reason was the per-year cap with
**3916** records. Those 3916 photos were fully read, decoded, landmark-detected and fingerprinted
only to be thrown away by a quota. Sampling per quarter removes exactly that waste: the quota
decision moves *before* the file is opened.

This does not contradict `DECISIONS.md` Id 4 ("read every photo file exactly once") or its
rejection of option B. Option B was rejected as a *filter* that would change **which** photos
are accepted (XMP regions win over the database box, `orientation` is unreliable, the dominant
exclusions need decoded pixels). Quarter sampling is different: the database only decides **which
photos are worth checking at all**, and the acceptance rules themselves are unchanged. It is
recorded as a new decision (Id 6) that qualifies Id 4.

---

## 1. Design

### 1.1 Quarter bucket

A bucket key is `(year, quarter)` with `quarter = (month - 1) // 3 + 1`, taken from
`ImageRaw.db_creation_date` (the digiKam `ImageInformation.creationDate`, already read).
Records without a database date cannot be bucketed and are always checked.

### 1.2 Candidate order inside a quarter

- `pick_high_rated_images = true` (default): the pool is `[rating >= 4]` first, then everything
  else (`rating` in `-1`, `0`, `1`, `2`, `3`, `NULL` are all treated as "not high rated",
  matching digiKam's habit of storing `-1` and `0` for unrated).
- `pick_high_rated_images = false`: one pool.
- Both pools are shuffled with a seeded `random.Random`, so a rerun picks the same sample and
  the serial/parallel equivalence test stays valid.

### 1.3 Iterative refill

```
round 0: check the unbucketed records (no DB date) in full
repeat:
    for every quarter with kept < limit and leftovers in its pool:
        take min(limit - kept, leftovers) not-yet-checked photos
    run the per-image stage on that batch (worker pool)
    apply the order-dependent filters (near-duplicate) to the survivors
    count the finally kept photos per quarter
until no quarter can take anything
```

"Smart batch size" = never take more than a quarter still needs, and never more than its pool
holds. A quarter whose pool is exhausted simply ends up with `n < max_images_per_same_quarter`.

### 1.4 Where the `similar_image` check runs

It stays exactly where it is today - a greedy pass in the parent process over the accepted
fingerprints, within 24 h and above `similarity_threshold`. Because the batches are processed
round by round, it naturally runs "once the images for the quarter are there", and its dropouts
are what triggers the next refill round. No new similarity logic is introduced.

### 1.5 Final cap

`apply_yearly_limit` becomes `apply_quarter_limit`: bucket by `(year, quarter)`, keep all when
the bucket is at or below the limit, otherwise `rule = "random"` samples `limit` of them or
`rule = "equal"` picks evenly spaced photos chronologically. The old cross-quarter round-robin
quota is gone - with a per-quarter cap there is nothing to redistribute, and a sparse quarter
must not steal slots from a full one. Reason code: `max_images_per_same_quarter_reached`.
In sampling mode this is a no-op for bucketed quarters (they are at or below the limit by
construction) and still caps the unbucketed records by their real capture date.

### 1.6 Parallelization

The batches already mix photos from many quarters, and the existing `ProcessPoolExecutor`
spreads a batch over all workers, so quarters are effectively processed in parallel already.
Nesting a second pool per quarter would only add process overhead and break the single
progress bar, so it is rejected. Within a round the work is independent per photo, which is
what the pool parallelizes.

### 1.7 Reporting

`CheckSummary` gains `checked` (photos that went through the per-image stage) and
`skipped_by_sampling` (photos never opened), so the speed-up is visible in
`output/report.json` and the console summary.

---

## 2. Implementation steps

- [ ] **1. Config.** `QualityConfig`: rename `max_images_per_same_year` ->
  `max_images_per_same_quarter`, `max_images_per_same_year_rule` ->
  `max_images_per_same_quarter_rule`, rename the `"none"` validator, add
  `pick_high_rated_images: bool = True`.
- [ ] **2. Database rating.** `ImageRaw.db_rating: int | None`; add `ii.rating` to the
  digiKam query in `read_images_from_digikam_db()`.
- [ ] **3. `apply_quarter_limit`.** Quarter buckets, new reason code/message/details.
- [ ] **4. `QuarterSampler`** in [`check_images.py`](./src/face_movie/check_images/check_images.py)
  plus the round loop in `check_and_process_images`, active only for
  `paths.input_source = "digikam_db"` with a non-`None` limit.
- [ ] **5. Summary/report/CLI output** for `checked` and `skipped_by_sampling`.
- [ ] **6. Docs:** [`config.toml`](./config.toml), [`README.md`](./README.md),
  `DECISIONS.md` Id 6.
- [ ] **7. Tests:** rename the two cap tests, rewrite the read-once guard for quarter
  semantics, add quarter-sampling tests (high-rating preference, `pick_high_rated_images = false`,
  refill after near-duplicate dropouts, insufficient photos, unbucketed records,
  "unsampled files are never opened").
- [ ] **8. Verify:** `uv run ruff check src tests`, `uv run pytest -q`, and a real
  `--dry-run` against the digiKam library to record the new timings.

---

## 3. Result (filled in while implementing)

to be filled in
