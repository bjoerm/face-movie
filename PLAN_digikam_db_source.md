# Plan: digiKam Database as Image Source

Goal: let `input_source = "digikam_db"` mode read the photo list straight from `digikam4.db`
instead of copying photos into `input/`, without ever locking the database.

Status legend: `[x]` done and verified, `[ ]` still to do.

## 1. Already in place

- `[x]` `src/face_movie/read_images/digikam_db.py` exists: read-only SQLite access
  (`file:<path>?mode=ro` + `PRAGMA query_only = ON`, `timeout=5.0`, connection closed
  **before** any image file is opened), person-tag lookup, `AlbumRoots` resolution
  (incl. Windows `volumeid:?uuid=` -> drive letter via `GetVolumeInformationW`),
  `tagRegion` XML parsing, creation-date parsing, ambiguous-region flag.
- `[x]` `PathsConfig` already has `input_source` (`folder` / `digikam_db`), `digikam_db_path`,
  `digikam_album_root` plus the `"none"`/`""` -> `None` validator; `ImageRaw` already carries
  `db_face_region`, `db_ambiguous_region`, `db_creation_date`.
- `[x]` Verified against the real DB copy in `temp/`: tag `<name hidden for privacy reasons>` (id 238) found,
  album root resolved to `E:\Bilder\Fotos`, image paths exist on disk, `tagRegion` rects parse
  and fit the image bounds. No lock taken.
- `[x]` `main.py`: imports `read_images_from_digikam_db`, resolves `digikam_db_path` /
  `digikam_album_root` relative to the config file, adds `--input-source` and `--digikam-db`
  overrides, prints `Image source  : digiKam DB <path>` instead of the `Input folder` line,
  branches the loading call, errors clearly when `input_source = "digikam_db"` but no DB path
  is set, and catches `RuntimeError` from DB access.
- `[x]` `config.toml`: `[paths] input_source`, `digikam_db_path`, `digikam_album_root` documented
  with the read-only/no-lock note and the RAW/video skip hint.
- `[x]` `DIGIKAM_DB_FINDINGS.md`: measured ratings, face-region properties, dates, other tables.

## 2. Remaining steps

### 2.1 Skip RAW and video files (must-do, currently missing)

- `[ ]` Import `SUPPORTED_EXTENSIONS` from `read_images.py` into `digikam_db.py`.
- `[ ]` Filter on `file_path.suffix.lower() not in SUPPORTED_EXTENSIONS` while building the
  record list, and report the number of skipped files once
  (e.g. `Skipped 307 unsupported files (RAW/video) from the digiKam database.`).
  Reason: the DB holds `.arw` 303 and `.nef` 4 rows for `<name hidden for privacy reasons>` (~15 % of her photos);
  without the filter each one becomes an `Error reading image ...` line.
- `[ ]` Keep the filter in the parent process (before the read loop) so the count is exact and
  the tqdm progress bar only covers real work.

### 2.2 Tests (must not depend on `temp/digikam4.db`)

- `[ ]` New `tests/test_digikam_db.py` that builds a small digiKam-shaped SQLite DB in `tmp_path`
  (`AlbumRoots` with a `path=` identifier, `Albums`, `Images`, `ImageTags`, `Tags`,
  `ImageTagProperties`, `ImageInformation`) and asserts:
  - paths resolve through the album root + `relativePath`,
  - `.arw` / `.mp4` rows are skipped,
  - `status = 3` rows are excluded,
  - `tagRegion` parses into `db_face_region`, two regions set `db_ambiguous_region`,
  - `ignoredFace` rows are never used as a person region,
  - `creationDate` `2020-05-04T10:11:12.000` parses,
  - a missing person tag returns `[]`, a missing DB file raises `FileNotFoundError`,
  - the DB file bytes are unchanged afterwards and no `-wal`/`-shm` sidecar appears.
- `[ ]` Unit tests for `parse_digikam_rect_xml` (valid, zero width, malformed, empty) and
  `resolve_album_root_path` (`path=` URI, override wins, unknown volume uuid -> `None`).
- `[ ]` Config test: `input_source="digikam_db"` validates, unknown value raises,
  `digikam_db_path = "none"` -> `None`.

### 2.3 Use the DB metadata in the checking stage (design decision)

- `[ ]` Decide the fallback policy and state it in the docs. Proposed:
  - `db_face_region` is used **only when XMP/sidecar has no region for the target person**;
    XMP stays authoritative when both exist.
  - DB boxes are absolute pixels of the *stored* image, so they must be mapped through the
    EXIF orientation before use in the upright coordinate system (measured: `ImageInformation.orientation`
    is `0` and the sampled files had EXIF orientation `1`, so no mismatch in practice - but the
    mapping must still be implemented for rotated photos).
  - `db_ambiguous_region` maps to the existing `ambiguous_person_region` reason code.
  - `db_creation_date` is used only when EXIF and XMP both lack a timestamp
    (`date_source = "digikam_db"`), which rescues scanned photos currently dropped as
    `missing_timestamp_data`.
- `[ ]` Note: worker processes currently rebuild `ImageRaw` from the path only
  (`_check_worker_task`), so the three DB fields must be passed along in the payload tuple
  or re-read from the DB - otherwise the fallback silently works only in single-worker mode.
- `[ ]` Add `region_source` / `date_source` labels (`digikam_db`) to the report output.

### 2.4 Documentation and housekeeping

- `[ ]` `README.md`: one bullet on `input_source`, `digikam_db_path`, `digikam_album_root`.
- `[ ]` `AGENT_TASKS_FACE_MOVIE.md`: add the three `[paths]` keys to the config sample.
- `[ ]` Tick the `# Import from digikam` section in `NEXT_STEPS_202612.md` with a short
  `=> Done:` note (counts + no-lock statement), matching the style of the other items.
- `[ ]` Delete the scratch probes `_tmp_db_probe.py`, `_tmp_db_probe2.py`,
  `_tmp_db_probe3.py`, `_tmp_probe4.py` (and `_tmp_probe5.py` if it gets created).
- `[ ]` Leave `temp/digikam4.db` alone - the user deletes it; nothing may depend on it.

### 2.5 Validation

- `[ ]` `& .\.venv\Scripts\python.exe -m ruff check src tests`
- `[ ]` `& .\.venv\Scripts\python.exe -m pytest -q` (expect the current 28 plus the new DB tests)
- `[ ]` Real run while `temp/digikam4.db` still exists:
  `--dry-run --digikam-db temp/digikam4.db` -> expect ~1691 candidate photos after the RAW filter
  (1290 jpg + 401 png), and confirm digiKam can stay open meanwhile.

## 3. Ideas beyond this task (from `DIGIKAM_DB_FINDINGS.md`)

- `[quality] min_rating` filter (digiKam stores `-1` and `0` both as "unrated").
- `autodetectedFace` / `faceToTrain` as region fallback, `ignoredFace` as a veto.
- `Pick Label Rejected` / `Color Label *` tag joins to skip photos the user rejected.
- `ImagePositions` / `ImageMetadata` / `ImageProperties` for trip- or lens-based selection.
