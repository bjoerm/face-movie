"""Read-only, non-locking access to digiKam's SQLite database (digikam4.db)."""

from __future__ import annotations

import ctypes
import logging
import os
import sqlite3
import xml.etree.ElementTree as ET
from collections import defaultdict
from datetime import datetime
from pathlib import Path
from typing import List
from urllib.parse import parse_qs, urlparse

from tqdm import tqdm

from face_movie.pydantic_models.pydantic_models import ImageRaw
from face_movie.read_images.metadata import normalize_person_name
from face_movie.read_images.read_images import SUPPORTED_EXTENSIONS

logger = logging.getLogger(__name__)


def _get_windows_drive_uuids() -> dict[str, Path]:
    """Map lowercase 8-char Windows volume serial numbers to drive root paths."""
    if os.name != "nt":
        return {}
    mapping: dict[str, Path] = {}
    kernel32 = ctypes.windll.kernel32
    for letter in "ABCDEFGHIJKLMNOPQRSTUVWXYZ":
        root = f"{letter}:\\"
        if kernel32.GetDriveTypeW(root) in (2, 3, 4, 6):
            serial = ctypes.c_uint32()
            ok = kernel32.GetVolumeInformationW(root, None, 0, ctypes.byref(serial), None, None, None, 0)
            if ok:
                mapping[f"{serial.value:08x}".lower()] = Path(root)
    return mapping


def resolve_album_root_path(
    identifier: str,
    specific_path: str,
    album_root_override: Path | None = None,
    drive_uuids: dict[str, Path] | None = None,
) -> Path | None:
    """
    Resolve a digiKam AlbumRoots (identifier, specificPath) pair to a local filesystem path.
    Supports Windows volumeid:?uuid=..., path=... URIs, and explicit album_root_override.
    """
    rel_specific = specific_path.lstrip("/\\")

    if album_root_override is not None:
        return album_root_override

    parsed = urlparse(identifier or "")
    qs = parse_qs(parsed.query)

    if "path" in qs and qs["path"]:
        base = Path(qs["path"][0])
        return base / rel_specific if rel_specific else base

    if "uuid" in qs and qs["uuid"]:
        uuid_val = qs["uuid"][0].strip().lower()
        uuids = drive_uuids if drive_uuids is not None else _get_windows_drive_uuids()
        if uuid_val in uuids:
            return uuids[uuid_val] / rel_specific

    # POSIX / direct path fallback
    cand = Path(specific_path)
    if cand.exists():
        return cand

    return None


def parse_digikam_rect_xml(rect_xml: str) -> tuple[int, int, int, int] | None:
    """Parse digiKam ImageTagProperties tagRegion XML '<rect x="..." y="..." width="..." height="..."/>'."""
    if not rect_xml:
        return None
    try:
        elem = ET.fromstring(rect_xml.strip())
    except ET.ParseError:
        return None
    if elem.tag != "rect":
        return None
    try:
        x = int(round(float(elem.attrib["x"])))
        y = int(round(float(elem.attrib["y"])))
        w = int(round(float(elem.attrib["width"])))
        h = int(round(float(elem.attrib["height"])))
    except (KeyError, ValueError):
        return None
    if w <= 0 or h <= 0:
        return None
    return (x, y, w, h)


def _parse_db_datetime(raw: str | None) -> datetime | None:
    if not raw:
        return None
    s = str(raw).strip()
    if not s:
        return None
    for fmt in ("%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d"):
        try:
            return datetime.strptime(s[:19], fmt)
        except ValueError:
            continue
    try:
        return datetime.fromisoformat(s.replace("Z", "+00:00")).replace(tzinfo=None)
    except ValueError:
        return None


def read_images_from_digikam_db(
    db_path: Path,
    person_name: str,
    album_root_override: Path | None = None,
    show_progress: bool = True,
    excluded_names: list[str] | None = None,
) -> List[ImageRaw]:
    """
    Query digiKam's SQLite database strictly read-only for images tagged with person_name,
    close the database immediately, and return path-only records without loading photo bytes.

    'excluded_names' drops every photo that is also tagged with one of those persons, so the
    target person never appears together with them. The decision is taken in SQL, which keeps
    the excluded photos from ever being opened later on.

    The photo files are read once later, by the 'Checking images' stage, so a large library
    neither doubles its disk I/O nor has to fit into memory here.
    """
    if not db_path.is_file():
        raise FileNotFoundError(f"digiKam database not found: '{db_path}'")

    target_norm = normalize_person_name(person_name)
    excluded_norms = {normalize_person_name(name) for name in excluded_names if name and name.strip()} if excluded_names else set()
    uri = f"file:{db_path.resolve()}?mode=ro"

    try:
        conn = sqlite3.connect(uri, uri=True, timeout=5.0)
    except sqlite3.Error as exc:
        raise RuntimeError(f"Could not open digiKam database '{db_path}' in read-only mode: {exc}") from exc

    try:
        cur = conn.cursor()
        cur.execute("PRAGMA query_only = ON;")

        # 1. Find exact matching tag IDs for the target person
        tags = cur.execute("SELECT id, name FROM Tags").fetchall()
        matching_tag_ids = [tid for tid, tname in tags if tname and normalize_person_name(tname) == target_norm]
        if not matching_tag_ids:
            return []

        placeholders = ",".join("?" for _ in matching_tag_ids)

        # 1b. Find the tag IDs of the excluded persons and the image IDs they appear in
        excluded_image_ids: set[int] = set()
        if excluded_norms:
            excluded_tag_ids = [tid for tid, tname in tags if tname and normalize_person_name(tname) in excluded_norms]
            if excluded_tag_ids:
                excluded_placeholders = ",".join("?" for _ in excluded_tag_ids)
                excluded_image_ids = {
                    row[0]
                    for row in cur.execute(
                        f"SELECT DISTINCT imageid FROM ImageTags WHERE tagid IN ({excluded_placeholders})",
                        excluded_tag_ids,
                    ).fetchall()
                }

        # 2. Fetch album roots
        roots_raw = cur.execute("SELECT id, identifier, specificPath FROM AlbumRoots").fetchall()
        drive_uuids = _get_windows_drive_uuids()
        album_roots: dict[int, Path] = {}
        for root_id, ident, spec_path in roots_raw:
            resolved = resolve_album_root_path(ident or "", spec_path or "", album_root_override, drive_uuids)
            if resolved is not None:
                album_roots[root_id] = resolved

        # 3. Query confirmed image tags (status=1 visible, category=1 image)
        query = f"""
            SELECT
                i.id,
                a.albumRoot,
                a.relativePath,
                i.name,
                ii.creationDate,
                ii.rating,
                itp.value
            FROM ImageTags it
            JOIN Images i ON i.id = it.imageid
            JOIN Albums a ON a.id = i.album
            LEFT JOIN ImageInformation ii ON ii.imageid = i.id
            LEFT JOIN ImageTagProperties itp
                ON itp.imageid = it.imageid
                AND itp.tagid = it.tagid
                AND itp.property = 'tagRegion'
            WHERE it.tagid IN ({placeholders})
              AND i.status = 1
              AND i.category = 1
            ORDER BY i.id
        """
        rows = cur.execute(query, matching_tag_ids).fetchall()
    except sqlite3.Error as exc:
        raise RuntimeError(f"Failed querying digiKam database '{db_path}': {exc}") from exc
    finally:
        # Release database handle immediately before reading files from disk
        conn.close()

    # Group rows by imageid to detect multiple tagRegions for the same person
    grouped: dict[int, dict] = {}
    regions_by_img: dict[int, list[tuple[int, int, int, int]]] = defaultdict(list)

    excluded_by_person = len({row[0] for row in rows} & excluded_image_ids)

    for img_id, root_id, rel_path, filename, creation_str, rating_raw, rect_xml in rows:
        if img_id in excluded_image_ids:
            continue
        if img_id not in grouped:
            grouped[img_id] = {
                "root_id": root_id,
                "rel_path": rel_path or "",
                "filename": filename,
                "creation_date": _parse_db_datetime(creation_str),
                "rating": rating_raw if isinstance(rating_raw, int) else None,
            }
        rect = parse_digikam_rect_xml(rect_xml) if rect_xml else None
        if rect is not None:
            regions_by_img[img_id].append(rect)

    records: list[tuple[Path, tuple[int, int, int, int] | None, bool, datetime | None, int | None]] = []
    skipped_unsupported = 0
    for img_id, info in grouped.items():
        root_dir = album_roots.get(info["root_id"])
        if root_dir is None:
            continue
        rel = info["rel_path"].strip("/\\")
        file_path = (root_dir / rel / info["filename"]) if rel else (root_dir / info["filename"])
        if file_path.suffix.lower() not in SUPPORTED_EXTENSIONS:
            skipped_unsupported += 1
            continue
        regs = regions_by_img.get(img_id, [])
        ambiguous = len(regs) > 1
        db_region = regs[0] if len(regs) == 1 else None
        records.append((file_path, db_region, ambiguous, info["creation_date"], info["rating"]))

    if excluded_by_person and show_progress:
        tqdm.write(f"Skipped {excluded_by_person} photos that also show an excluded person.")

    if skipped_unsupported and show_progress:
        tqdm.write(f"Skipped {skipped_unsupported} unsupported files (RAW/video) from the digiKam database.")

    records.sort(key=lambda r: str(r[0]).lower())

    images: List[ImageRaw] = []
    missing_files = 0
    for file_path, db_region, ambiguous, db_dt, db_rating in records:
        if not file_path.is_file():
            missing_files += 1
            continue
        images.append(
            ImageRaw(
                path=file_path,
                db_face_region=db_region,
                db_ambiguous_region=ambiguous,
                db_creation_date=db_dt,
                db_rating=db_rating,
            )
        )

    if missing_files and show_progress:
        tqdm.write(f"Skipped {missing_files} database entries whose file is missing on disk.")

    return images
