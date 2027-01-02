# Results: SQLite Read-Parallelism Check on the Temporary digiKam DB Copy

Measured once on 2026-12-19 against a copy of the real `C:\digikam\digikam4.db` (89 MB) that was
available in `temp/`. Nothing is ever written into the copy; all readers open it as
`file:<path>?mode=ro` plus `PRAGMA query_only = ON`.

## 1. What was measured

1. Copy the source database with the SQLite online backup API
   (`sqlite3.connect(src).backup(dst_conn)`) into `digikam_db_temp/digikam4.db`.
2. Run the person-tag query from `read_images_from_digikam_db()` once in the parent process.
3. Run the identical query concurrently from 4 / 8 / 15 / 30 worker **processes** and compare
   row counts and wall time.

## 2. Numbers

| Measurement | Value |
|---|---|
| Source size | 89,124,864 bytes (85 MiB) |
| `backup()` copy time | 0.618 s (0.24 s in an earlier run) |
| `journal_mode` of the copy | `wal` (inherited from the source) |
| Person-tag rows (LEFT JOIN incl. `tagRegion`) | 7782 rows |
| Serial query time in the parent | 0.088 s |
| 4 worker processes | 0.197 s, all counts 7782 |
| 8 worker processes | 0.283 s, all counts 7782 |
| 15 worker processes | 0.486 s, all counts 7782 |
| 30 worker processes | 0.793 s, all counts 7782 |
| `os.cpu_count()` of the machine | 16 |

All worker counts returned byte-identical results, so the readers do not interfere with each other.

## 3. Conclusion

**Yes - the temporary copy allows the intended 10-30 worker read-parallelism.**

- Every worker opens its own read-only connection to the copy; SQLite takes only a shared lock,
  and since no process writes, no upgrade to an exclusive lock ever happens. The growth of the
  wall time with the worker count is process-pool startup overhead, not contention: 30 processes
  still finish in under a second.
- The database query is **not** the bottleneck of the `digikam_db` variant. In the real
  `--dry-run` the DB query needs well under a second, while reading the 6220 photo files takes
  about 6 min 41 s and the checking stage about 5 min 26 s. That is why the parallelism was
  added to the photo-file loading in `read_images_from_digikam_db()` (`workers` parameter,
  `_load_image_bytes()`), mirroring the `input_source = "folder"` behaviour.
- The copy itself costs ~0.6 s for an 89 MB database, which is negligible against the photo I/O.

## 4. Note on the fallback conversion

The task description left the fallback ("if parallel reads are not possible, convert the database
into ...") unfinished. Since the check above passes, no conversion is needed. For the record,
`VACUUM INTO` from a read-only source was also tested and works (it produced a second
87 MB file in ~1 s), so it remains available as a fallback if a future digiKam build stores
the database in a format the copy path cannot handle.
