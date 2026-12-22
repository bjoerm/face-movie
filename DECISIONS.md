# Architectural Decisions
Please use the following example format as a template to document relevant architectural decisions. The aim is to document it, so other AI agents can look up, the reasons for relevant decisions.
- **When deciding:** Append a brief entry to `DECISIONS.md` whenever you make a non-obvious architectural choice, add a dependency, or pick between competing approaches.
- **When overturning:** Do not delete old entries; change their status to `superseded` and append the new decision with the reason for the change.


## YYYY-MM-DD hh:mm - [Short Title] (Id: [Consecutive Decision Id])
- **Agent/Model**: [Which LLM are you? If you don't know or aren't allowed to answer, write that information]
- **Scope:** `src/path/**`
- **Question:** [What needed to be decided]
- **Decision:** [What was chosen — and why in 1-2 sentence]
- **Rejected:** [Alternative] ([why not])

## 2026-12-19 03:45 - Copy the digiKam database to a temp folder before reading (Id: 1)
- **Agent/Model**: Qwen 3.8 Flash Next Coder
- **Scope:** `src/face_movie/read_images/**`, `src/face_movie/main.py`
- **Question:** How to read `digikam4.db` fast while a live digiKam may hold the same file open.
- **Decision:** `digikam_temp_db.py` copies the database once with the SQLite online backup API from a `mode=ro` source into `digikam_db_temp/`, the whole run reads only that copy, and the context manager always deletes the folder afterwards. Copying costs ~0.6 s for an 89 MB database (measured in `RESULTS_SQLLITE_READ_CHECK.md`), which removes all contention with digiKam and makes the read path identical to `input_source = "folder"`.
- **Rejected:** Opening the live database read-only for every worker (shared locks still interact with digiKam's write transactions and force per-worker timeouts); `VACUUM INTO` as the primary path (works, but the backup API is the documented online-copy method and is faster here).

## 2026-12-19 03:45 - SQLModel for the digiKam schema validation (Id: 2)
- **Agent/Model**: Qwen 3.8 Flash Next Coder
- **Scope:** `src/face_movie/read_images/digikam_schema.py`, `pyproject.toml`
- **Question:** How to assert that a configured `digikam_db_path` really is a digiKam database with the expected tables and columns.
- **Decision:** Added the `sqlmodel` dependency and declared the six required digiKam 5.x tables as SQLModel classes; `validate_digikam_database()` compares them against `sqlite3` `PRAGMA table_info` output and raises `DigiKamDatabaseError` listing every missing table or column before any photo work starts. The models were corrected against the real database (`Albums` has no `name`, `Images` has no `root`/`baseFilename`/`checksum`, `Tags` has `pid`).
- **Rejected:** Hand-written column lists in a dict (duplicates the schema knowledge and does not fit the project's Pydantic style); raw SQLAlchemy Core (more verbose, no Pydantic-style validation).

## 2026-12-19 03:45 - Parallel photo loading in digiKam DB mode (Id: 3) - superseded by Id 4
- **Agent/Model**: Qwen 3.8 Flash Next Coder
- **Scope:** `src/face_movie/read_images/digikam_db.py`
- **Question:** Where the `digikam_db` variant actually spends its time, and what to parallelize.
- **Decision:** The SQL query is not the bottleneck (0.09 s for 7782 rows), so `read_images_from_digikam_db()` now takes a `workers` argument and loads the photo bytes in worker processes via `_load_image_bytes()`, passing only file paths across the process boundary; it falls back to serial loading on `BrokenProcessPool`. Unsupported suffixes (RAW/video) are filtered in the parent before the pool starts, so the progress bar and the skipped-file count stay exact.
- **Rejected:** Parallelizing the database query itself (measured: 4-30 workers all finish in well under a second, so it would only add process-pool overhead); shipping image bytes through a shared queue (memory blow-up on large libraries).

## 2026-12-19 14:30 - Read every photo file exactly once (Id: 4)
- **Agent/Model**: Qwen 3.8 Flash Next Coder
- **Scope:** `src/face_movie/read_images/**`, `src/face_movie/check_images/check_images.py`, `src/face_movie/pydantic_models/pydantic_models.py`
- **Question:** The `digikam_db` variant spent 6:41 in "Reading digiKam DB images" and 5:26 in "Checking images" on 6220 photos (~13 GB); should the reading stage be parallelized further, or should the digiKam database fields be used to filter photos before their bytes are read?
- **Decision:** The source stages (`read_images_from_folder`, `read_images_from_digikam_db`) now return path-only `ImageRaw` records (`image: bytes | None = None`, plus `load_bytes()`), and the checking stage is the single reader. This removes the previous double read of the whole library and keeps it out of memory; the reading stage collapses to a directory listing plus a `Path.is_file()` pre-filter. Accepted images are read once more when their bytes are attached to `ImageRefined` (84 of 6220 in the measured run), which is cheaper than pickling candidate bytes across the process boundary.
- **Rejected:** Filtering with the database's `ImageInformation.width/height` and `tagRegion` box (option B): the XMP region wins over the database region and deciding that requires opening the file, the dominant exclusions (`max_images_per_same_year_reached`, `similar_image`, `visibility_failed`, `landmarks_not_found`, `upscale_exceeded`) need decoded pixels or are order-dependent, and estimating `upscale_exceeded` from the database box would change which photos are accepted. Only 1.6 % of exclusions were database-derivable. Also rejected: keeping the eager parallel byte loading (Id 3) - it was parallel but still read every file twice.

## 2026-12-20 16:23 - Attach photo bytes only to the finally kept images (Id: 5)
- **Agent/Model**: Qwen 3.8 Flash Next Coder
- **Scope:** `src/face_movie/pydantic_models/**`, `src/face_movie/check_images/**`, `src/face_movie/generate_video/**`
- **Question:** Id 4 intended "every photo file is read exactly once", but the checking stage still measured 549.7 s on 6224 photos; where does the remaining cost go, and should the digiKam database fields be used to pre-filter photos instead?
- **Decision:** Measured with `temp/bench_parent.py`: 4000 records survive the per-image stage, so the parent read all 4000 files a second time (216.0 s, ~40 % of the stage) and held all their bytes while `apply_yearly_limit` then discarded 3916 of them. `ImageRefined.image` is now `bytes | None` with a `load_bytes()` helper mirroring `ImageRaw`; candidates are built byte-free, the near-duplicate filter and `apply_yearly_limit` run on them, and only the finally kept images (84 of 6224) are read. The stage drops to 326.6 s with a bit-identical outcome (same 84 accepted, same exclusion histogram), and the multi-GB candidate byte hold is gone. Two exact micro-wins ride along: `decode_upright_rgb` skips `ImageOps.exif_transpose` when orientation is in {0, 1} and skips `convert("RGB")` when the mode is already RGB, and `compute_face_blur_score` / `compute_image_fingerprint` are only computed when `check_blur` / `skip_similar_images` are enabled (`qa_details["blur_score"]` is `null` when not measured).
- **Rejected:** Option B again, now with numbers: the exact database pre-filter `min(ImageInformation.width, height) < min_face_size_px` matches 0 of 7753 images, the `tagRegion` estimate matches the 74 `face_too_small` exclusions only because those files have no XMP region overriding the database box (deciding that needs the file open), the dominant exclusions are order-dependent or need decoded pixels, and the database `orientation` column is unreliable (`0` for 1148 rows, one `65536`). Also rejected: a `draft("L", ...)`/`thumbnail` pre-decode for the fingerprint - it is ~2.5x cheaper but lossy, so it would change the similarity values and which photos are accepted.

## 2026-12-21 07:30 - Sample the photos to check per calendar quarter (Id: 6)
- **Agent/Model**: Qwen 3.8 Flash Next Coder
- **Scope:** `src/face_movie/check_images/**`, `src/face_movie/pydantic_models/**`, `src/face_movie/read_images/digikam_db.py`
- **Question:** After Id 4 and Id 5 the `digikam_db` run still checked all 6224 photos although `max_images_per_same_year` discarded 3916 of them; can the database decide which photos are worth opening at all?
- **Decision:** Yes - as a *sampling* decision, not a filter. `max_images_per_same_year` became `max_images_per_same_quarter` (bucket `(year, (month-1)//3+1)`, reason code `max_images_per_same_quarter_reached`), and in `input_source = "digikam_db"` mode with a non-`None` cap, `_QuarterSampler` pools the records per quarter from `ImageRaw.db_creation_date` and hands out only what each quarter still needs (`min(limit - kept, leftovers)`) in rounds; the per-image stage runs on that batch, the order-dependent near-duplicate filter runs per round, and its dropouts trigger the next refill round. A new `pick_high_rated_images` option (default `true`) puts digiKam star ratings 4/5 first in each pool (`ImageRaw.db_rating` added, `ii.rating` added to the query) and fills the rest randomly; ratings `-1`, `0`, `1`, `2`, `3` and `NULL` all count as "not high rated", matching digiKam storing `-1` and `0` for unrated. The pools are shuffled with a seed derived from the person name, the option, and the sorted path list, so reruns and serial/parallel runs pick the same photos. Records without a database date cannot be bucketed and are always checked. `CheckSummary` gained `checked` / `skipped_by_sampling` so the effect is visible in `report.json` and the console. This qualifies Id 4: the read-once invariant is untouched, and the acceptance rules are unchanged - only the set of photos that is offered for checking is decided by the database.
- **Rejected:** Nesting a second worker pool per quarter (the batches already mix quarters and the existing `ProcessPoolExecutor` spreads them over all workers; a nested pool only adds process startup overhead and breaks the single progress bar); keeping the old cross-quarter round-robin quota inside `apply_quarter_limit` (with a per-quarter cap there is nothing to redistribute, and a sparse quarter must not steal slots from a full one); sampling in `input_source = "folder"` mode (without the database there is no cheap quarter and rating index, so the old "check everything, cap afterwards" behaviour stays).


## 2026-12-21 12:00 - Generated output file name instead of a fixed one (Id: 7)
- **Agent/Model**: Qwen 3.8 Flash Next Coder
- **Scope:** `src/face_movie/pydantic_models/**`, `src/face_movie/generate_video/generate_video.py`, `src/face_movie/main.py`, `config.toml`
- **Question:** The rendered video was always `paths.output_video = "./output/face_movie.mp4"`, so every run overwrote the previous one and the file said nothing about person or length; the requested name is `<YYYYMMDD> - <first name> (<x>sec) Face Movie.mp4`.
- **Decision:** `paths.output_video` became `paths.output_dir` (default `./output`, CLI flag `--output-dir`), and `build_video_filename()` in `generate_video.py` derives the file name: the **run date** (`date.today()`), the **first whitespace token** of `person.name` (digiKam face tags are `Firstname Lastname`, so the given name is the first token), and `int(round(total_duration))` seconds. `create_face_movie()` resolves the name after `total_duration` is computed, and `main.py` builds it once from the already computed `expected_duration` and passes it as `output_path=`, so the printed path and the written file can never differ (also across midnight). Illegal Windows file-name characters (`<> " / \ | ? *`, control characters) are replaced by a space and collapsed; umlauts are kept.
- **Rejected:** Keeping `output_video` as a full path and only renaming its stem (a configured file path and a derived file name contradict each other - one of them would be silently ignored); the date of the first/last photo as `YYYYMMDD` (a face movie spans many capture years, so no photo date describes it, and the manually renamed files in `output/` already use the run date); probing the finished file with ffprobe/OpenCV for the duration (`compute_total_video_duration()` already yields the exact value before encoding); floor instead of round for the seconds (8.8 s reads better as `9sec` than `8sec`).
