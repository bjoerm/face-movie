# digiKam Database Findings (digikam4.db)

Measured against a copy of the real `C:\digikam\digikam4.db` (89 MB) placed in `temp/` on 2026-12-18.
The numbers below describe that library; the schema itself is digiKam 5.x standard.

All access is done strictly read-only (`file:<path>?mode=ro` plus `PRAGMA query_only = ON`) and the
connection is closed before any image file is opened, so a concurrently running digiKam is never blocked.
The database uses `journal_mode = wal` and `busy_timeout = 5000`.

## 1. Tables

`AlbumRoots`, `Albums`, `DownloadHistory`, `ImageComments`, `ImageCopyright`, `ImageHistory`,
`ImageInformation`, `ImageMetadata`, `ImagePositions`, `ImageProperties`, `ImageRelations`,
`ImageTagProperties`, `ImageTags`, `Images`, `Searches`, `Settings`, `TagProperties`, `Tags`,
`TagsTree`, `VideoMetadata`.

`Images.status` / `Images.category` control visibility and media type. In this library:
`(1,1)` = 126160 visible images, `(1,2)` = 5010, `(1,3)` = 4, `(3,1)` = 6, `(3,2)` = 2.
The query in `read_images_from_digikam_db()` keeps only `status = 1 AND category = 1`.

## 2. Album roots need Windows volume serials

`AlbumRoots.identifier` is `volumeid:?uuid=aaa156c6&fileuuid=...` with `specificPath = '/Bilder/Fotos'`.
The `uuid` is the NTFS volume serial, so it must be matched against the drives of the machine via
`GetVolumeInformationW` (implemented in `_get_windows_drive_uuids()`). On this machine it resolved to
`E:\Bilder\Fotos`. Other digiKam builds use `path=...` URIs, which are handled directly.

## 3. File types (why RAW filtering matters)

Extension histogram over all 131182 rows of `ImageInformation`:

| Extension | Count |
|---|---|
| `.jpg` | 101809 |
| `.arw` | 19791 |
| `.mp4` | 4252 |
| `.png` | 3274 |
| `.heic` | 987 |
| `.mov` | 646 |
| `.jpeg` | 118 |
| `.nef` | 118 |
| `.avi` | 86 |
| `.tif` | 44 |
| `.gif` | 19 |
| `.mpg` | 11 |
| `.mkv` | 7 |
| `.3gp` | 5 |
| `.mts` | 4 |
| `.dng` | 4 |
| `.m4a` | 3 |
| `.wmv`, `.cr3`, `.mp3`, `.xcf` | 1 each |

For the configured person tag `<name hidden for privacy reasons>` (tag id 238, `status = 1 AND category = 1`) there are
2001 images: `.jpg` 1290, `.png` 401, `.arw` 303, `.nef` 4 — roughly 15 % of her photos are RAW and
must be skipped, otherwise every RAW row turns into a failed decode.

## 4. Ratings (`ImageInformation.rating`)

Whole library: `NULL` 1162, `-1` 75698, `0` 51890, `1` 5, `2` 10, `3` 535, `4` 1354, `5` 528.

Important: digiKam stores **`-1` and `0` both as "unrated"**, so a naive `rating >= 1` filter is the
right way to express "rated at all". For `<name hidden for privacy reasons>`: `-1` 837, `0` 1118, `3` 4, `4` 28, `5` 11.

**Future idea:** a `[quality] min_rating` option that only accepts photos the user actually rated,
which would cut the Renate set from 2001 to 43 hand-picked photos.

## 5. Face regions (`ImageTagProperties`)

`ImageTagProperties(imageid, tagid, property, value)`; property counts:

| Property | Count | Meaning |
|---|---|---|
| `tagRegion` | 58102 | confirmed manual face box for that tag |
| `ignoredFace` | 36574 | region the user explicitly rejected |
| `autodetectedFace` | 24650 | box from digiKam's own face detector |
| `faceToTrain` | 21728 | box used for face recognition training |
| `faceTagExtendedData` | 1284 | `"<rect .../>,<tagid>"` |
| `autodetectedPerson` | 6 | |

The `tagRegion` value is XML: `<rect x="805" y="667" width="128" height="149"/>`.

**Coordinate space differs from XMP.** These are *absolute pixel* coordinates of the *stored* image,
while the XMP MWG-RS boxes used by `check_images.py` are normalized `[0,1]` center boxes. Verified on
12 sampled photos: the DB boxes fit inside the on-disk pixel bounds. Note that `ImageInformation.orientation`
is `0` (unspecified) for the sampled rows and the files' own EXIF orientation was `1`, so no rotation
mismatch appeared in the sample — but a general implementation should still map DB boxes through the
EXIF orientation before they are used in the upright coordinate system.

Region multiplicity for `<name hidden for privacy reasons>`: 1995 images carry exactly one `tagRegion`, 3 carry two
(`db_ambiguous_region` is set for those, matching the existing `ambiguous_person_region` reason code).

**Future ideas:**
- Use `autodetectedFace` / `faceToTrain` as a fallback when a photo has no confirmed `tagRegion`.
- Use `ignoredFace` to *reject* a box that MediaPipe would otherwise accept.
- Compare DB `tagRegion` with the XMP box and warn when digiKam and the sidecar disagree.

## 6. Dates

`ImageInformation.creationDate` is never NULL for the Renate set and uses the format
`2003-11-28T13:42:55.000`. `digitizationDate` and `timeZone` are also available.

**Future idea:** fall back to the DB `creationDate` when EXIF and XMP both lack a timestamp — that
would rescue scanned photos that currently end up as `missing_timestamp_data`.

## 7. Other tables worth mining later

- `ImagePositions` (36730 rows): `latitude`, `longitude`, `altitude`, `tilt`, `roll`, `accuracy` —
  enables "only photos from this trip" selection.
- `ImageMetadata`: `make`, `model`, `lens`, `aperture`, `focalLength`, ... — enables "only 50 mm portraits".
- `ImageProperties(imageid, property, value)`: `country`, `countryCode`, `city`, ... — cheap location filter.
- `ImageComments` / `ImageCopyright`: free text, could drive album titles in the video.
- `Tags` also contains the pseudo-hierarchy `_Digikam_Internal_Tags_`, `Color Label *` and
  `Pick Label *` (`None` / `Rejected` / `Pending` / `Accepted`). 277 of the Renate photos carry
  `Pick Label None`, so a "skip rejected/unpicked photos" filter is easy to express as a tag join.

## 8. Encoding caution

The Windows console mangles non-ASCII tag names (`Björn` prints as `Bj?rn`), but the database stores
proper UTF-8. Never compare person names via console output — compare the decoded Python strings
through `normalize_person_name()`.
