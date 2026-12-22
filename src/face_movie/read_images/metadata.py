"""EXIF and XMP metadata parsing for digiKam face regions and creation dates."""

from __future__ import annotations

import math
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Literal

from PIL import Image

XMP_NS = {
    "rdf": "http://www.w3.org/1999/02/22-rdf-syntax-ns#",
    "mwg-rs": "http://www.metadataworkinggroup.com/schemas/regions/",
    "stArea": "http://ns.adobe.com/xmp/sType/Area#",
    "stDim": "http://ns.adobe.com/xap/1.0/sType/Dimensions#",
    "MP": "http://ns.microsoft.com/photo/1.2/",
    "MPRI": "http://ns.microsoft.com/photo/1.2/t/RegionInfo#",
    "MPReg": "http://ns.microsoft.com/photo/1.2/t/Region#",
    "exif": "http://ns.adobe.com/exif/1.0/",
    "photoshop": "http://ns.adobe.com/photoshop/1.0/",
    "xap": "http://ns.adobe.com/xap/1.0/",
    "tiff": "http://ns.adobe.com/tiff/1.0/",
}

MWG_NS = XMP_NS["mwg-rs"]
STAREA_NS = XMP_NS["stArea"]
STDIM_NS = XMP_NS["stDim"]
MPREG_NS = XMP_NS["MPReg"]
RDF_NS = XMP_NS["rdf"]


@dataclass(frozen=True)
class ParsedRegion:
    """A single parsed face region before pixel mapping."""

    person_name: str
    x_norm: float  # top-left normalized [0, 1]
    y_norm: float  # top-left normalized [0, 1]
    w_norm: float  # normalized width
    h_norm: float  # normalized height
    schema: Literal["mwg", "mp"]
    source_kind: Literal["sidecar", "embedded"]
    applied_w: int | None = None
    applied_h: int | None = None
    region_type: str | None = None


def normalize_person_name(name: str) -> str:
    """Normalize whitespace and case for exact person matching."""
    return " ".join(name.split()).casefold()


def extract_embedded_xmp(image_bytes: bytes) -> str | None:
    """Extract embedded <x:xmpmeta> XML packet from raw image bytes."""
    start = image_bytes.find(b"<x:xmpmeta")
    if start == -1:
        return None
    end = image_bytes.find(b"</x:xmpmeta>", start)
    if end == -1:
        return None
    return image_bytes[start : end + len(b"</x:xmpmeta>")].decode("utf-8", errors="replace")


def find_xmp_sidecar(image_path: Path) -> Path | None:
    """Locate a digiKam/XMP sidecar file for the given image path."""
    candidates = [
        Path(f"{image_path}.xmp"),
        image_path.with_suffix(".xmp"),
    ]
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    return None


def _safe_float(val: str | None) -> float | None:
    if val is None:
        return None
    try:
        num = float(val.strip())
    except ValueError:
        return None
    return num if math.isfinite(num) else None


def _safe_int(val: str | None) -> int | None:
    f = _safe_float(val)
    if f is None:
        return None
    return int(round(f))


def _get_attr_or_child(elem: ET.Element, ns: str, local: str) -> str | None:
    attr = elem.attrib.get(f"{{{ns}}}{local}")
    if attr is not None:
        return attr
    child = elem.find(f"{{{ns}}}{local}")
    if child is not None and child.text is not None:
        return child.text
    return None


def parse_xmp_regions(xmp_xml: str, source_kind: Literal["sidecar", "embedded"]) -> list[ParsedRegion]:
    """Parse MWG-RS and Microsoft Photo 1.2 face regions from an XMP XML string."""
    try:
        root = ET.fromstring(xmp_xml)
    except ET.ParseError:
        return []

    regions: list[ParsedRegion] = []

    # 1. MWG-RS regions (preferred standard)
    for mwg_block in root.findall(".//mwg-rs:Regions", XMP_NS):
        applied_w: int | None = None
        applied_h: int | None = None
        dim_elem = mwg_block.find("mwg-rs:AppliedToDimensions", XMP_NS)
        if dim_elem is not None:
            applied_w = _safe_int(_get_attr_or_child(dim_elem, STDIM_NS, "w"))
            applied_h = _safe_int(_get_attr_or_child(dim_elem, STDIM_NS, "h"))

        for desc in mwg_block.findall(".//mwg-rs:RegionList//rdf:Description", XMP_NS):
            name = _get_attr_or_child(desc, MWG_NS, "Name")
            if not name or not name.strip():
                continue
            rtype = _get_attr_or_child(desc, MWG_NS, "Type")
            if rtype and rtype.strip().lower() not in {"face", "person"}:
                continue

            area = desc.find("mwg-rs:Area", XMP_NS)
            if area is None:
                continue

            cx = _safe_float(_get_attr_or_child(area, STAREA_NS, "x"))
            cy = _safe_float(_get_attr_or_child(area, STAREA_NS, "y"))
            w = _safe_float(_get_attr_or_child(area, STAREA_NS, "w"))
            h = _safe_float(_get_attr_or_child(area, STAREA_NS, "h"))
            unit = (_get_attr_or_child(area, STAREA_NS, "unit") or "normalized").strip().lower()

            if cx is None or cy is None or w is None or h is None:
                continue

            if unit == "pixel" and applied_w and applied_h and applied_w > 0 and applied_h > 0:
                cx /= applied_w
                w /= applied_w
                cy /= applied_h
                h /= applied_h
            elif unit != "normalized":
                continue

            # MWG-RS stores (x, y) as center; convert to top-left
            regions.append(
                ParsedRegion(
                    person_name=name.strip(),
                    x_norm=cx - w / 2.0,
                    y_norm=cy - h / 2.0,
                    w_norm=w,
                    h_norm=h,
                    schema="mwg",
                    source_kind=source_kind,
                    applied_w=applied_w,
                    applied_h=applied_h,
                    region_type=rtype,
                )
            )

    if regions:
        return regions

    # 2. Fallback: Microsoft Photo 1.2 (MP:RegionInfo)
    for li in root.findall(".//MPRI:Regions//rdf:li", XMP_NS):
        name = _get_attr_or_child(li, MPREG_NS, "PersonDisplayName")
        rect_str = _get_attr_or_child(li, MPREG_NS, "Rectangle")
        if not name or not name.strip() or not rect_str:
            continue
        parts = [p.strip() for p in rect_str.split(",")]
        if len(parts) != 4:
            continue
        vals = [_safe_float(p) for p in parts]
        if any(v is None for v in vals):
            continue
        x, y, w, h = vals[0], vals[1], vals[2], vals[3]
        assert x is not None and y is not None and w is not None and h is not None
        regions.append(
            ParsedRegion(
                person_name=name.strip(),
                x_norm=x,
                y_norm=y,
                w_norm=w,
                h_norm=h,
                schema="mp",
                source_kind=source_kind,
            )
        )

    return regions


def transform_normalized_box(x: float, y: float, w: float, h: float, exif_orientation: int) -> tuple[float, float, float, float]:
    """Transform a normalized top-left box from raw sensor orientation to upright orientation."""
    if exif_orientation == 1:
        return (x, y, w, h)
    if exif_orientation == 2:
        return (1.0 - x - w, y, w, h)
    if exif_orientation == 3:
        return (1.0 - x - w, 1.0 - y - h, w, h)
    if exif_orientation == 4:
        return (x, 1.0 - y - h, w, h)
    if exif_orientation == 5:
        return (y, x, h, w)
    if exif_orientation == 6:
        return (1.0 - y - h, x, h, w)
    if exif_orientation == 7:
        return (1.0 - y - h, 1.0 - x - w, h, w)
    if exif_orientation == 8:
        return (y, 1.0 - x - w, h, w)
    return (x, y, w, h)


def map_region_to_upright_pixels(
    region: ParsedRegion,
    raw_size: tuple[int, int],
    upright_size: tuple[int, int],
    exif_orientation: int,
) -> tuple[int, int, int, int] | None:
    """
    Map a normalized region to upright pixel coordinates (x, y, width, height).
    Returns None if the region is invalid or completely outside the image.
    """
    x, y, w, h = region.x_norm, region.y_norm, region.w_norm, region.h_norm
    if w <= 0.0 or h <= 0.0:
        return None

    # If AppliedToDimensions matches the unrotated raw dimensions and EXIF orientation rotates/transposes,
    # transform the box to match the upright image.
    raw_w, raw_h = raw_size
    up_w, up_h = upright_size
    if exif_orientation != 1 and region.applied_w and region.applied_h:
        if region.applied_w == raw_w and region.applied_h == raw_h and (raw_w != up_w or raw_h != up_h):
            x, y, w, h = transform_normalized_box(x, y, w, h, exif_orientation)

    # Convert to pixels
    x1 = x * up_w
    y1 = y * up_h
    x2 = (x + w) * up_w
    y2 = (y + h) * up_h

    # Check if completely outside image bounds
    if x2 <= 0 or y2 <= 0 or x1 >= up_w or y1 >= up_h:
        return None

    # Clamp minor boundary overshoots
    ix1 = max(0, int(round(x1)))
    iy1 = max(0, int(round(y1)))
    ix2 = min(up_w, int(round(x2)))
    iy2 = min(up_h, int(round(y2)))

    pw = ix2 - ix1
    ph = iy2 - iy1
    if pw <= 0 or ph <= 0:
        return None

    return (ix1, iy1, pw, ph)


def map_db_pixels_to_upright_pixels(
    db_box: tuple[int, int, int, int],
    raw_size: tuple[int, int],
    upright_size: tuple[int, int],
    exif_orientation: int,
) -> tuple[int, int, int, int] | None:
    """
    Map a digiKam database 'tagRegion' box to upright pixel coordinates.

    digiKam stores the box as absolute pixels of the *stored* (unrotated) image, so it is
    normalized against raw_size, rotated with the EXIF orientation, and converted back to
    pixels of the upright image. Returns None if the box is invalid or outside the image.
    """
    x, y, w, h = db_box
    raw_w, raw_h = raw_size
    up_w, up_h = upright_size
    if raw_w <= 0 or raw_h <= 0 or w <= 0 or h <= 0:
        return None

    nx, ny, nw, nh = transform_normalized_box(x / raw_w, y / raw_h, w / raw_w, h / raw_h, exif_orientation)

    x1 = nx * up_w
    y1 = ny * up_h
    x2 = (nx + nw) * up_w
    y2 = (ny + nh) * up_h
    if x2 <= 0 or y2 <= 0 or x1 >= up_w or y1 >= up_h:
        return None

    ix1 = max(0, int(round(x1)))
    iy1 = max(0, int(round(y1)))
    ix2 = min(up_w, int(round(x2)))
    iy2 = min(up_h, int(round(y2)))
    pw = ix2 - ix1
    ph = iy2 - iy1
    if pw <= 0 or ph <= 0:
        return None
    return (ix1, iy1, pw, ph)


def collect_face_regions(
    image_path: Path,
    image_bytes: bytes,
    read_embedded_xmp: bool = True,
    read_xmp_sidecars: bool = True,
) -> list[ParsedRegion]:
    """
    Read face regions from XMP sidecar and/or embedded XMP according to configured priority.
    Priority: XMP sidecar (if enabled and contains regions) -> embedded XMP (if enabled).
    """
    if read_xmp_sidecars:
        sidecar_path = find_xmp_sidecar(image_path)
        if sidecar_path is not None:
            try:
                sidecar_xml = sidecar_path.read_text(encoding="utf-8", errors="replace")
                regions = parse_xmp_regions(sidecar_xml, source_kind="sidecar")
                if regions:
                    return regions
            except OSError:
                pass

    if read_embedded_xmp:
        embedded_xml = extract_embedded_xmp(image_bytes)
        if embedded_xml:
            regions = parse_xmp_regions(embedded_xml, source_kind="embedded")
            if regions:
                return regions

    return []


def _parse_datetime_str(raw: object) -> datetime | None:
    if not raw:
        return None
    s = str(raw).strip()
    if not s:
        return None
    # Strip trailing timezone offset if present for naive chronological sorting
    for fmt in (
        "%Y:%m:%d %H:%M:%S",
        "%Y-%m-%dT%H:%M:%S",
        "%Y-%m-%d %H:%M:%S",
        "%Y:%m:%d %H:%M",
        "%Y-%m-%d",
    ):
        try:
            return datetime.strptime(s[:19], fmt)
        except ValueError:
            continue
    try:
        return datetime.fromisoformat(s.replace("Z", "+00:00")).replace(tzinfo=None)
    except ValueError:
        return None


def extract_creation_date(pil_image: Image.Image, embedded_xmp: str | None = None) -> tuple[datetime | None, str]:
    """
    Extract creation date from EXIF (DateTimeOriginal primary) or XMP fallbacks.
    Never uses filesystem mtime.
    """
    try:
        exif = pil_image.getexif()
        if exif:
            exif_ifd = exif.get_ifd(0x8769)
            candidates = [
                (exif_ifd.get(36867) or exif.get(36867), "exif:DateTimeOriginal"),
                (exif_ifd.get(36868) or exif.get(36868), "exif:DateTimeDigitized"),
                (exif.get(306), "exif:DateTime"),
            ]
            for raw_val, source in candidates:
                dt = _parse_datetime_str(raw_val)
                if dt is not None:
                    return dt, source
    except Exception:
        pass

    if embedded_xmp:
        try:
            root = ET.fromstring(embedded_xmp)
            for desc in root.findall(".//rdf:Description", XMP_NS):
                for ns_key, attr_name, label in [
                    ("exif", "DateTimeOriginal", "xmp:DateTimeOriginal"),
                    ("photoshop", "DateCreated", "xmp:DateCreated"),
                    ("xap", "CreateDate", "xmp:CreateDate"),
                ]:
                    val = _get_attr_or_child(desc, XMP_NS[ns_key], attr_name)
                    dt = _parse_datetime_str(val)
                    if dt is not None:
                        return dt, label
        except ET.ParseError:
            pass

    return None, "filename_fallback"
