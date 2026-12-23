"""Drop photos that also show an explicitly excluded person (folder source mode)."""

from __future__ import annotations

from pathlib import Path
from typing import Sequence

from face_movie.pydantic_models.pydantic_models import ImageRaw
from face_movie.read_images.metadata import collect_face_regions, normalize_person_name


def _tagged_person_names(
    raw: ImageRaw,
    read_embedded_xmp: bool,
    read_xmp_sidecars: bool,
) -> set[str]:
    """Collect the person names of all face regions of one photo.

    The sidecar is tried first because it is a small text file; the photo itself is only
    opened when no sidecar carries the regions. The bytes are not kept on the record, so
    the library never has to fit into memory.
    """
    names: set[str] = set()

    if read_xmp_sidecars:
        for region in collect_face_regions(raw.path, b"", read_embedded_xmp=False, read_xmp_sidecars=True):
            names.add(region.person_name)

    if not names and read_embedded_xmp:
        try:
            image_bytes = raw.load_bytes()
        except OSError:
            return names
        for region in collect_face_regions(raw.path, image_bytes, read_embedded_xmp=True, read_xmp_sidecars=False):
            names.add(region.person_name)

    return names


def filter_excluded_persons(
    images: list[ImageRaw],
    excluded_names: Sequence[str] | None,
    read_embedded_xmp: bool = True,
    read_xmp_sidecars: bool = True,
) -> tuple[list[ImageRaw], list[tuple[Path, list[str]]]]:
    """
    Split the photos into those that may be used and those that also show an excluded person.

    Returns ``(kept, dropped)`` where ``dropped`` holds the path and the matching excluded
    names of every photo that was removed. ``excluded_names`` of None or empty keeps every photo.
    """
    if not excluded_names:
        return images, []

    excluded_norms = {normalize_person_name(name) for name in excluded_names if name and name.strip()}
    if not excluded_norms:
        return images, []

    kept: list[ImageRaw] = []
    dropped: list[tuple[Path, list[str]]] = []

    for raw in images:
        names = _tagged_person_names(raw, read_embedded_xmp, read_xmp_sidecars)
        hits = sorted({name for name in names if normalize_person_name(name) in excluded_norms})
        if hits:
            dropped.append((raw.path, hits))
        else:
            kept.append(raw)

    return kept, dropped
