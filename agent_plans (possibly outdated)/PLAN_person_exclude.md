# PLAN: Exclude persons from the selected photos

## Goal

`[person].name` selects the target person. Add `[person].exclude`, default `None`,
optionally a list of person names. If a photo also carries a face tag of one of those
persons, the photo must not be used, so the target person appears without the excluded
person in the frame.

## Semantics

- `exclude = None` (default) or `exclude = []` -> feature off, behaviour unchanged.
- Names are matched exactly like `name`: whitespace collapsed, case-insensitive.
- A photo is dropped as soon as *one* excluded person is tagged in it.
- Excluding the target person itself is a configuration error (it would drop everything).
- Names that do not exist in the collection/database are simply ignored.

## Where the decision is made

| Source mode | Where | Why there |
| --- | --- | --- |
| `digikam_db` | SQL in `read_images_from_digikam_db()` | The database already knows every face tag, so photos can be dropped before their bytes are ever opened. Keeps the "read every photo file exactly once" invariant (DECISIONS.md Id 4/5). |
| `folder` | New `read_images/exclude_persons.py` filter, called from `main.py` | The checking stage is the only other place that knows the XMP face tags, but it must stay untouched; the filter reads only the XMP packet (sidecar first, embedded only when no sidecar has regions) and never keeps photo bytes. |

## Steps

1. `pydantic_models.py` - `PersonConfig.exclude: list[str] | None = None`, validated
   (trim, drop duplicates, reject empty entries, reject the target name, `[] -> None`).
2. `read_images/digikam_db.py` - `excluded_names` parameter: resolve the excluded tag ids
   from `Tags`, collect their `ImageTags.imageid`s, skip those rows, report the count.
3. `read_images/exclude_persons.py` - `filter_excluded_persons()` for folder mode.
4. `main.py` - pass the config through both source modes, add the repeatable
   `--exclude-person` CLI override, print the dropped photos, add `exclude` to `report.json`.
5. `config.toml` / `README.md` - document the option.
6. `DECISIONS.md` - append the ADR entry.
7. `tests/test_person_exclude.py` - config validation, folder-mode filter, digiKam DB filter.

## Test data

`tests/sample_images/` carries the face tags in embedded XMP. The folder-mode filter is
tested on synthetic sidecar files (no real names beyond "Jennifer Aniston"), the DB filter
on a minimal in-memory digiKam schema.
