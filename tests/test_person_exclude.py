"""Tests for the 'person.exclude' option (persons that must not share a photo with the target person)."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest
from pydantic import ValidationError

from face_movie.pydantic_models.pydantic_models import ImageRaw, PersonConfig
from face_movie.read_images.digikam_db import read_images_from_digikam_db
from face_movie.read_images.exclude_persons import filter_excluded_persons


def test_exclude_defaults_to_none():
    assert PersonConfig(name="Jennifer Aniston").exclude is None


def test_exclude_is_trimmed_and_deduplicated():
    cfg = PersonConfig(name="Jennifer Aniston", exclude=["  Max    Mustermann ", "Max Mustermann", "Sabrina Mustermann"])
    assert cfg.exclude == ["Max Mustermann", "Sabrina Mustermann"]


def test_empty_exclude_list_disables_the_feature():
    assert PersonConfig(name="Jennifer Aniston", exclude=[]).exclude is None


def test_exclude_rejects_blank_names():
    with pytest.raises(ValidationError):
        PersonConfig(name="Jennifer Aniston", exclude=["   "])


def test_exclude_rejects_the_target_person():
    with pytest.raises(ValidationError):
        PersonConfig(name="Jennifer Aniston", exclude=["JENNIFER  Aniston"])


def _write_sidecar(image_path: Path, names: list[str]) -> None:
    """Write a minimal MWG-RS XMP sidecar that tags one face region per given person."""
    image_path.write_bytes(b"placeholder")
    regions = []
    for index, name in enumerate(names):
        regions.append(
            f'<rdf:li><rdf:Description rdf:about="" mwg-rs:Name="{name}" mwg-rs:Type="Face">'
            f'<mwg-rs:Area stArea:x="{0.2 + index * 0.3}" stArea:y="0.3" stArea:w="0.2" stArea:h="0.2"'
            ' stArea:unit="normalized"/></rdf:Description></rdf:li>'
        )
    (image_path.with_name(f"{image_path.name}.xmp")).write_text(
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<x:xmpmeta xmlns:x="adobe:ns:meta/">'
        '<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">'
        '<rdf:Description rdf:about="" xmlns:mwg-rs="http://www.metadataworkinggroup.com/schemas/regions/"'
        ' xmlns:stArea="http://ns.adobe.com/xmp/sType/Area#">'
        '<mwg-rs:Regions rdf:parseType="Resource">'
        '<mwg-rs:RegionList><rdf:Seq>'
        f'{"".join(regions)}'
        "</rdf:Seq></mwg-rs:RegionList>"
        "</mwg-rs:Regions>"
        "</rdf:Description>"
        "</rdf:RDF>"
        "</x:xmpmeta>",
        encoding="utf-8",
    )


def test_folder_filter_drops_photos_that_show_an_excluded_person(tmp_path: Path):
    solo = tmp_path / "solo.jpg"
    two_persons = tmp_path / "two_persons.jpg"
    _write_sidecar(solo, ["Jennifer Aniston"])
    _write_sidecar(two_persons, ["Jennifer Aniston", "Max Mustermann"])

    images = [ImageRaw(path=solo), ImageRaw(path=two_persons)]
    kept, dropped = filter_excluded_persons(images, ["max   MUSTERMANN"])

    assert [img.path.name for img in kept] == ["solo.jpg"]
    assert dropped == [(two_persons, ["Max Mustermann"])]


def test_folder_filter_without_exclusions_keeps_everything(tmp_path: Path):
    solo = tmp_path / "solo.jpg"
    _write_sidecar(solo, ["Jennifer Aniston"])
    images = [ImageRaw(path=solo)]

    assert filter_excluded_persons(images, None) == (images, [])
    assert filter_excluded_persons(images, ["Unknown Person"]) == (images, [])


def _create_digikam_db(db_path: Path, album_root: Path) -> None:
    """Create the smallest digiKam schema the reader needs: two persons over three photos."""
    with sqlite3.connect(db_path) as conn:
        conn.executescript(
            """
            CREATE TABLE AlbumRoots (id INTEGER, identifier TEXT, specificPath TEXT);
            CREATE TABLE Albums (id INTEGER, albumRoot INTEGER, relativePath TEXT);
            CREATE TABLE Images (id INTEGER, name TEXT, album INTEGER, status INTEGER, category INTEGER);
            CREATE TABLE Tags (id INTEGER, name TEXT);
            CREATE TABLE ImageTags (imageid INTEGER, tagid INTEGER);
            CREATE TABLE ImageInformation (imageid INTEGER, creationDate TEXT, rating INTEGER);
            CREATE TABLE ImageTagProperties (imageid INTEGER, tagid INTEGER, property TEXT, value TEXT);

            INSERT INTO Albums VALUES (1, 1, '');
            INSERT INTO Images VALUES (10, 'solo.jpg', 1, 1, 1);
            INSERT INTO Images VALUES (20, 'shared.jpg', 1, 1, 1);
            INSERT INTO Images VALUES (30, 'other.jpg', 1, 1, 1);
            INSERT INTO Tags VALUES (1, 'Jennifer Aniston');
            INSERT INTO Tags VALUES (2, 'Max Mustermann');
            INSERT INTO ImageTags VALUES (10, 1);
            INSERT INTO ImageTags VALUES (20, 1);
            INSERT INTO ImageTags VALUES (20, 2);
            INSERT INTO ImageTags VALUES (30, 2);
            """
        )
        conn.execute("INSERT INTO AlbumRoots VALUES (?, ?, ?)", (1, "", str(album_root)))
        conn.commit()


def test_digikam_db_excludes_photos_that_show_an_excluded_person(tmp_path: Path):
    album_root = tmp_path / "albums"
    album_root.mkdir()
    for name in ("solo.jpg", "shared.jpg", "other.jpg"):
        (album_root / name).write_bytes(b"placeholder")
    db_path = tmp_path / "digikam4.db"
    _create_digikam_db(db_path, album_root)

    without = read_images_from_digikam_db(db_path, "Jennifer Aniston", show_progress=False)
    assert [img.path.name for img in without] == ["shared.jpg", "solo.jpg"]

    with_exclude = read_images_from_digikam_db(
        db_path,
        "Jennifer Aniston",
        excluded_names=["Max Mustermann", "Unknown Person"],
        show_progress=False,
    )
    assert [img.path.name for img in with_exclude] == ["solo.jpg"]
