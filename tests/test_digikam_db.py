"""Tests for the digiKam database source: schema validation, temp copy, and image reading."""

from __future__ import annotations

import io
import sqlite3
from datetime import datetime
from pathlib import Path

import pytest
from PIL import Image

from face_movie.check_images.check_images import check_and_process_images
from face_movie.check_images.landmarks import FaceLandmarksResult
from face_movie.pydantic_models.pydantic_models import (
    FaceMovieConfig,
    ImageRaw,
    PathsConfig,
    PersonConfig,
    PerformanceConfig,
    QualityConfig,
)
from face_movie.read_images.digikam_db import parse_digikam_rect_xml, resolve_album_root_path
from face_movie.read_images.digikam_db import read_images_from_digikam_db
from face_movie.read_images.digikam_schema import DigiKamDatabaseError, validate_digikam_database
from face_movie.read_images.digikam_temp_db import copy_digikam_database, temporary_digikam_database

PERSON = "Jennifer Aniston"


def make_image_file(path: Path) -> None:
    """Write a tiny valid JPEG so the reader can load the bytes."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(
        bytes.fromhex(
            "ffd8ffe0001045494f450000ffd9"
        )
    )


def create_digikam_db(db_path: Path, album_root: Path) -> None:
    """
    Build a minimal digiKam-shaped SQLite database in tmp_path.

    Layout: one album root (path= identifier), one album, and tagged images covering
    jpg / png / RAW / video / hidden-file / ambiguous-region / multi-region cases.
    """
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path)
    conn.executescript(
        """
        CREATE TABLE AlbumRoots (id INTEGER, label TEXT, status INTEGER, type INTEGER,
                                 identifier TEXT, specificPath TEXT);
        CREATE TABLE Albums (id INTEGER, albumRoot INTEGER, relativePath TEXT);
        CREATE TABLE Images (id INTEGER, album INTEGER, name TEXT, status INTEGER, category INTEGER);
        CREATE TABLE ImageTags (imageid INTEGER, tagid INTEGER);
        CREATE TABLE Tags (id INTEGER, pid INTEGER, name TEXT);
        CREATE TABLE ImageTagProperties (imageid INTEGER, tagid INTEGER, property TEXT, value TEXT);
        CREATE TABLE ImageInformation (imageid INTEGER, rating INTEGER, creationDate TEXT,
                                       orientation INTEGER, width INTEGER, height INTEGER);
        """
    )
    conn.execute("INSERT INTO AlbumRoots (id, label, status, type, identifier, specificPath) VALUES (1, 'X', 0, 1, 'path=/unused', ?)", (str(album_root),))
    conn.execute("INSERT INTO Albums (id, albumRoot, relativePath) VALUES (1, 1, '/sub')")
    conn.execute("INSERT INTO Tags (id, pid, name) VALUES (10, 0, 'Jennifer Aniston')")
    conn.execute("INSERT INTO Tags (id, pid, name) VALUES (11, 0, 'Matt LeBlanc')")

    rows = [
        (1, "photo_ok.jpg", 1, 1, 5),
        (2, "photo_png.png", 1, 1, -1),
        (3, "raw_file.arw", 1, 1, 0),
        (4, "clip.mp4", 1, 1, 3),
        (5, "hidden_raw.nef", 1, 1, 4),
        (6, "photo_two_regions.jpg", 1, 1, 1),
        (7, "photo_other_person.jpg", 1, 1, 2),
        (8, "photo_deleted.jpg", 3, 1, 5),
        (9, "photo_no_region.jpg", 1, 1, 0),
    ]
    for img_id, name, status, category, rating in rows:
        conn.execute(
            "INSERT INTO Images (id, album, name, status, category) VALUES (?,?,?,?,?)",
            (img_id, 1, name, status, category),
        )
        if img_id != 7:
            conn.execute("INSERT INTO ImageTags (imageid, tagid) VALUES (?,?)", (img_id, 10))
        conn.execute(
            "INSERT INTO ImageInformation (imageid, rating, creationDate, orientation, width, height) VALUES (?,?,?,?,?,?)",
            (img_id, rating, "2020-05-04T10:11:12.000", 0, 600, 400),
        )
    conn.execute("INSERT INTO ImageTags (imageid, tagid) VALUES (?,?)", (7, 11))

    rect = '<rect x="100" y="80" width="120" height="150"/>'
    # Image 9 has only an "ignoredFace" property, so it must stay region-less.
    for img_id in (1, 2, 3, 4, 5, 8):
        conn.execute("INSERT INTO ImageTagProperties (imageid, tagid, property, value) VALUES (?,?,?,?)", (img_id, 10, "tagRegion", rect))
    conn.execute("INSERT INTO ImageTagProperties (imageid, tagid, property, value) VALUES (?,?,?,?)", (6, 10, "tagRegion", rect))
    conn.execute("INSERT INTO ImageTagProperties (imageid, tagid, property, value) VALUES (?,?,?,?)", (6, 10, "tagRegion", '<rect x="10" y="10" width="20" height="20"/>'))
    conn.execute("INSERT INTO ImageTagProperties (imageid, tagid, property, value) VALUES (?,?,?,?)", (7, 11, "tagRegion", rect))
    conn.execute("INSERT INTO ImageTagProperties (imageid, tagid, property, value) VALUES (?,?,?,?)", (9, 10, "ignoredFace", rect))
    conn.commit()
    conn.close()


@pytest.fixture
def digikam_db(tmp_path: Path) -> tuple[Path, Path]:
    album_root = tmp_path / "library"
    db_path = tmp_path / "data" / "digikam4.db"
    for name in ("photo_ok.jpg", "photo_png.png", "raw_file.arw", "clip.mp4", "hidden_raw.nef",
                 "photo_two_regions.jpg", "photo_other_person.jpg", "photo_deleted.jpg", "photo_no_region.jpg"):
        make_image_file(album_root / "sub" / name)
    create_digikam_db(db_path, album_root)
    return db_path, album_root


def test_read_images_from_digikam_db(digikam_db: tuple[Path, Path]) -> None:
    db_path, album_root = digikam_db
    images = read_images_from_digikam_db(db_path, PERSON, show_progress=False)

    names = [img.path.name for img in images]
    assert names == ["photo_no_region.jpg", "photo_ok.jpg", "photo_png.png", "photo_two_regions.jpg"]

    ok = next(img for img in images if img.path.name == "photo_ok.jpg")
    assert ok.db_face_region == (100, 80, 120, 150)
    assert ok.db_ambiguous_region is False
    assert ok.db_creation_date == datetime(2020, 5, 4, 10, 11, 12)
    assert ok.db_rating == 5

    two = next(img for img in images if img.path.name == "photo_two_regions.jpg")
    assert two.db_face_region is None
    assert two.db_ambiguous_region is True
    assert two.db_rating == 1

    # digiKam stores both -1 and 0 for "unrated"; both stay as they are in the database.
    unrated = next(img for img in images if img.path.name == "photo_no_region.jpg")
    assert unrated.db_face_region is None
    assert unrated.db_rating == 0

    no_region = next(img for img in images if img.path.name == "photo_no_region.jpg")
    assert no_region.db_face_region is None
    assert no_region.db_ambiguous_region is False


def test_read_images_does_not_load_photo_bytes(digikam_db: tuple[Path, Path]) -> None:
    """The source stage only resolves paths; the checking stage is the single reader."""
    db_path, _album_root = digikam_db
    images = read_images_from_digikam_db(db_path, PERSON, show_progress=False)
    assert images
    assert all(img.image is None for img in images)
    # The bytes are still reachable on demand, exactly once per file.
    assert all(img.load_bytes() for img in images)


def test_read_images_skips_missing_files(digikam_db: tuple[Path, Path]) -> None:
    db_path, album_root = digikam_db
    (album_root / "sub" / "photo_ok.jpg").unlink()
    images = read_images_from_digikam_db(db_path, PERSON, show_progress=False)
    assert "photo_ok.jpg" not in [img.path.name for img in images]


def test_read_images_leaves_database_untouched(digikam_db: tuple[Path, Path]) -> None:
    db_path, _album_root = digikam_db
    before = db_path.read_bytes()
    read_images_from_digikam_db(db_path, PERSON, show_progress=False)
    assert db_path.read_bytes() == before
    assert not (db_path.parent / "digikam4.db-wal").exists()
    assert not (db_path.parent / "digikam4.db-shm").exists()


def test_missing_person_tag_returns_empty(digikam_db: tuple[Path, Path]) -> None:
    db_path, _album_root = digikam_db
    assert read_images_from_digikam_db(db_path, "Nobody Else", show_progress=False) == []


def test_missing_db_file_raises(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        read_images_from_digikam_db(tmp_path / "nope.db", PERSON, show_progress=False)


def test_validate_digikam_database_accepts_real_shape(digikam_db: tuple[Path, Path]) -> None:
    db_path, _album_root = digikam_db
    validate_digikam_database(db_path)


def test_validate_digikam_database_rejects_missing_table(tmp_path: Path) -> None:
    db_path = tmp_path / "broken.db"
    conn = sqlite3.connect(db_path)
    conn.execute("CREATE TABLE Albums (id INTEGER, name TEXT, albumRoot INTEGER, relativePath TEXT)")
    conn.commit()
    conn.close()
    with pytest.raises(DigiKamDatabaseError, match="ImageTagProperties"):
        validate_digikam_database(db_path)


def test_validate_digikam_database_rejects_missing_column(tmp_path: Path) -> None:
    db_path = tmp_path / "broken.db"
    conn = sqlite3.connect(db_path)
    for ddl in (
        "CREATE TABLE AlbumRoots (id INTEGER, identifier TEXT, specificPath TEXT)",
        "CREATE TABLE Albums (id INTEGER, name TEXT, albumRoot INTEGER, relativePath TEXT)",
        "CREATE TABLE Images (id INTEGER, name TEXT, album INTEGER, status INTEGER, category INTEGER)",
        "CREATE TABLE ImageInformation (imageid INTEGER, rating INTEGER, width INTEGER, height INTEGER)",
        "CREATE TABLE Tags (id INTEGER, pid INTEGER, name TEXT)",
        "CREATE TABLE ImageTags (imageid INTEGER, tagid INTEGER)",
        "CREATE TABLE ImageTagProperties (imageid INTEGER, tagid INTEGER, property TEXT, value TEXT)",
    ):
        conn.execute(ddl)
    conn.commit()
    conn.close()
    with pytest.raises(DigiKamDatabaseError, match="ImageInformation.creationDate"):
        validate_digikam_database(db_path)


def test_validate_digikam_database_rejects_non_database(tmp_path: Path) -> None:
    path = tmp_path / "notes.txt"
    path.write_text("not a database", encoding="utf-8")
    with pytest.raises(DigiKamDatabaseError):
        validate_digikam_database(path)


def test_temporary_digikam_database_cleans_up(digikam_db: tuple[Path, Path], tmp_path: Path) -> None:
    db_path, _album_root = digikam_db
    temp_dir = tmp_path / "digikam_db_temp"
    temp_dir.mkdir()
    (temp_dir / "stale.db").write_bytes(b"stale")
    with temporary_digikam_database(db_path, temp_dir) as copy:
        assert copy.is_file()
        assert copy.stat().st_size > 0
        assert read_images_from_digikam_db(copy, PERSON, show_progress=False)
        assert temp_dir.is_dir()
    assert not temp_dir.exists()


def test_temporary_digikam_database_cleans_up_on_error(digikam_db: tuple[Path, Path], tmp_path: Path) -> None:
    db_path, _album_root = digikam_db
    temp_dir = tmp_path / "digikam_db_temp"
    with pytest.raises(RuntimeError):
        with temporary_digikam_database(db_path, temp_dir):
            raise RuntimeError("boom")
    assert not temp_dir.exists()


def test_copy_digikam_database_missing_source(tmp_path: Path) -> None:
    with pytest.raises(DigiKamDatabaseError, match="not found"):
        copy_digikam_database(tmp_path / "missing.db", tmp_path / "digikam_db_temp")


def test_copy_digikam_database_rejects_file_as_temp_dir(digikam_db: tuple[Path, Path], tmp_path: Path) -> None:
    db_path, _album_root = digikam_db
    blocker = tmp_path / "digikam_db_temp"
    blocker.write_text("in the way", encoding="utf-8")
    with pytest.raises(DigiKamDatabaseError, match="not a directory"):
        copy_digikam_database(db_path, blocker)


def test_parse_digikam_rect_xml() -> None:
    assert parse_digikam_rect_xml('<rect x="100" y="80" width="120" height="150"/>') == (100, 80, 120, 150)
    assert parse_digikam_rect_xml('<rect x="1.4" y="2.6" width="10.2" height="20.4"/>') == (1, 3, 10, 20)
    assert parse_digikam_rect_xml("") is None
    assert parse_digikam_rect_xml("not xml") is None
    assert parse_digikam_rect_xml('<rect x="0" y="0" width="0" height="10"/>') is None
    assert parse_digikam_rect_xml('<rect x="0" y="0"/>') is None
    assert parse_digikam_rect_xml("<box/>") is None


def test_resolve_album_root_path(tmp_path: Path) -> None:
    assert resolve_album_root_path("volumeid:?path=/ignored", "sub", None) == Path("/ignored") / "sub"
    assert resolve_album_root_path("volumeid:?path=/ignored", "sub", tmp_path) == tmp_path
    assert resolve_album_root_path("volumeid:?uuid=deadbeef", "sub", None, {"deadbeef": tmp_path}) == tmp_path / "sub"
    assert resolve_album_root_path("volumeid:?uuid=ffffffff", "sub", None, {"deadbeef": tmp_path}) is None
    assert resolve_album_root_path(f"volumeid:?path={tmp_path.as_posix()}", "", None, {}) == tmp_path


def test_db_region_fallback_used_when_xmp_missing(tmp_path: Path) -> None:
    """A photo without XMP regions but with a database region is accepted via the DB fallback."""
    img_path = tmp_path / "db_only.jpg"
    img_path.write_bytes(_tiny_jpeg())
    raw = ImageRaw(path=img_path, image=img_path.read_bytes(), db_face_region=(0, 0, 4, 4), db_creation_date=datetime(2010, 1, 2, 3, 4, 5))

    cfg = FaceMovieConfig(
        paths=PathsConfig(input_dir=tmp_path, output_dir=tmp_path),
        person=PersonConfig(name=PERSON),
        quality=QualityConfig(min_face_size_px=1, max_upscale_factor=100.0, check_visibility=False),
        performance=PerformanceConfig(cpu_workers=1),
    )
    result = check_and_process_images([raw], cfg, landmark_detector=_NullDetector(), show_progress=False)
    assert result.summary.person_matched == 1
    assert result.summary.excluded_by_reason == {"landmarks_not_found": 1}


def test_db_ambiguous_region_excluded(tmp_path: Path) -> None:
    img_path = tmp_path / "amb.jpg"
    img_path.write_bytes(_tiny_jpeg())
    raw = ImageRaw(path=img_path, image=img_path.read_bytes(), db_ambiguous_region=True)
    cfg = FaceMovieConfig(
        paths=PathsConfig(input_dir=tmp_path, output_dir=tmp_path),
        person=PersonConfig(name=PERSON),
        performance=PerformanceConfig(cpu_workers=1),
    )
    result = check_and_process_images([raw], cfg, landmark_detector=_NullDetector(), show_progress=False)
    assert result.summary.excluded_by_reason == {"ambiguous_person_region": 1}
    assert result.summary.person_matched == 1


def test_db_date_used_when_exif_and_xmp_missing(tmp_path: Path) -> None:
    img_path = tmp_path / "no_date.jpg"
    img_path.write_bytes(_tiny_jpeg())
    raw = ImageRaw(path=img_path, image=img_path.read_bytes(), db_face_region=(0, 0, 4, 4), db_creation_date=datetime(2011, 2, 3, 4, 5, 6))
    cfg = FaceMovieConfig(
        paths=PathsConfig(input_dir=tmp_path, output_dir=tmp_path),
        person=PersonConfig(name=PERSON),
        quality=QualityConfig(min_face_size_px=1, max_upscale_factor=100.0, check_visibility=False),
        performance=PerformanceConfig(cpu_workers=1),
    )
    result = check_and_process_images([raw], cfg, landmark_detector=_NULL_DETECTOR, show_progress=False)
    # Without the database date the image would be dropped as 'missing_timestamp_data'.
    assert result.summary.excluded_by_reason == {"landmarks_not_found": 1}
    assert result.summary.missing_date_count == 0


def test_checking_stage_reads_path_only_records(tmp_path: Path) -> None:
    """Records without preloaded bytes are read by the checking stage, and accepted ones keep them."""
    img_path = tmp_path / "lazy.jpg"
    img_path.write_bytes(_tiny_jpeg())
    raw = ImageRaw(path=img_path, db_face_region=(0, 0, 8, 8), db_creation_date=datetime(2010, 1, 2, 3, 4, 5))
    assert raw.image is None

    cfg = FaceMovieConfig(
        paths=PathsConfig(input_dir=tmp_path, output_dir=tmp_path),
        person=PersonConfig(name=PERSON),
        quality=QualityConfig(min_face_size_px=1, max_upscale_factor=100.0, check_visibility=False),
        performance=PerformanceConfig(cpu_workers=1),
    )
    result = check_and_process_images([raw], cfg, landmark_detector=_FIXED_DETECTOR, show_progress=False)
    assert result.summary.accepted == 1
    assert result.accepted[0].image  # bytes attached for the renderer
    assert raw.image is None  # the source record is not filled up with bytes


def test_checking_stage_reports_missing_file(tmp_path: Path) -> None:
    """A path-only record whose file vanished is excluded as 'decode_error'."""
    raw = ImageRaw(path=tmp_path / "gone.jpg", db_face_region=(0, 0, 8, 8))
    cfg = FaceMovieConfig(
        paths=PathsConfig(input_dir=tmp_path, output_dir=tmp_path),
        person=PersonConfig(name=PERSON),
        performance=PerformanceConfig(cpu_workers=1),
    )
    result = check_and_process_images([raw], cfg, landmark_detector=_NULL_DETECTOR, show_progress=False)
    assert result.summary.excluded_by_reason == {"decode_error": 1}


def _tiny_jpeg() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (8, 8), "white").save(buf, format="JPEG")
    return buf.getvalue()


class _NullDetector:
    """Detector stub that finds no landmarks, so only the region/date logic is exercised."""

    def detect_in_region(self, rgb_image, pixel_box):  # noqa: ANN001, ARG002
        return None

    def close(self) -> None:
        return None


_NULL_DETECTOR = _NullDetector()


class _FixedDetector:
    """Detector stub returning plausible landmarks for the tiny 8x8 test photo."""

    def detect_in_region(self, rgb_image, pixel_box, pad_ratio=0.35):  # noqa: ANN001, ARG002
        return FaceLandmarksResult(
            left_eye=(2.0, 3.0),
            right_eye=(6.0, 3.0),
            nose_tip=(4.0, 5.0),
            mouth_left=(3.0, 6.5),
            mouth_right=(5.0, 6.5),
            mouth_center=(4.0, 6.5),
            inter_ocular_px=4.0,
            roll_deg=0.0,
            yaw_ratio=0.0,
            inside_region_ratio=1.0,
        )

    def close(self) -> None:
        return None


_FIXED_DETECTOR = _FixedDetector()


def _gradient_jpeg() -> bytes:
    """A non-constant 8x8 photo, so its fingerprint is not the zero vector."""
    buf = io.BytesIO()
    Image.frombytes("L", (8, 8), bytes(range(64))).save(buf, format="JPEG", quality=100)
    return buf.getvalue()


def _db_config(tmp_path: Path, **quality) -> FaceMovieConfig:
    """Config in 'digikam_db' mode, so quarter sampling is active."""
    return FaceMovieConfig(
        paths=PathsConfig(input_source="digikam_db", input_dir=tmp_path, output_dir=tmp_path),
        person=PersonConfig(name=PERSON),
        quality=QualityConfig(min_face_size_px=1, max_upscale_factor=100.0, check_visibility=False, **quality),
        performance=PerformanceConfig(cpu_workers=1),
    )


def _raw(tmp_path: Path, name: str, data: bytes, day: int, rating: int | None) -> ImageRaw:
    path = tmp_path / name
    path.write_bytes(data)
    return ImageRaw(path=path, db_face_region=(0, 0, 8, 8), db_creation_date=datetime(2010, 1, day, 10, 0, 0), db_rating=rating)


def test_quarter_sampler_offers_high_rated_first() -> None:
    """The sampler hands out the digiKam 4/5-star photos of a quarter before the rest."""
    from face_movie.check_images.check_images import _QuarterSampler

    images = [
        ImageRaw(path=Path(f"p{i}.jpg"), db_creation_date=datetime(2010, 1, 1 + i), db_rating=rating)
        for i, rating in enumerate([0, 5, -1, 3, 4, None])
    ]
    cfg = FaceMovieConfig(person=PersonConfig(name=PERSON), quality=QualityConfig(max_images_per_same_quarter=2))
    batch = _QuarterSampler(images, cfg).next_batch()
    assert sorted(i.db_rating for i in batch) == [4, 5]

    # A fixed sampling_seed means a rerun samples the same photos in the same order.
    seeded_cfg = FaceMovieConfig(
        person=PersonConfig(name=PERSON),
        quality=QualityConfig(max_images_per_same_quarter=2, sampling_seed=42),
    )
    seeded_first = [i.path.name for i in _QuarterSampler(images, seeded_cfg).next_batch()]
    seeded_second = [i.path.name for i in _QuarterSampler(images, seeded_cfg).next_batch()]
    assert seeded_first == seeded_second

    cfg_off = cfg.model_copy(update={"quality": cfg.quality.model_copy(update={"pick_high_rated_images": False})})
    batch_off = _QuarterSampler(images, cfg_off).next_batch()
    assert len(batch_off) == 2
    # Without the rating preference the same seed offers a different pair.
    assert [i.path.name for i in batch_off] != [i.path.name for i in batch]


def test_quarter_sampling_prefers_high_rated_and_refills(tmp_path: Path, monkeypatch) -> None:
    """
    Two identical 5-star photos plus one different 0-star photo in one quarter, cap 2:
    the high-rated pair is checked first, the near-duplicate dropout opens the next round.
    """
    reads: list[Path] = []
    original = ImageRaw.load_bytes

    def counting_load_bytes(self: ImageRaw) -> bytes:
        reads.append(self.path)
        return original(self)

    monkeypatch.setattr(ImageRaw, "load_bytes", counting_load_bytes)

    white = _tiny_jpeg()
    images = [
        _raw(tmp_path, "white_1.jpg", white, 1, 5),
        _raw(tmp_path, "white_2.jpg", white, 2, 5),
        _raw(tmp_path, "gradient.jpg", _gradient_jpeg(), 3, 0),
    ]
    cfg = _db_config(tmp_path, max_images_per_same_quarter=2)
    result = check_and_process_images(images, cfg, landmark_detector=_FIXED_DETECTOR, show_progress=False)

    assert result.summary.checked == 3
    assert result.summary.skipped_by_sampling == 0
    assert result.summary.accepted == 2
    assert result.summary.excluded_by_reason == {"similar_image": 1}
    assert result.excluded[0].path.name in {"white_1.jpg", "white_2.jpg"}
    accepted_names = {p.path.name for p in result.accepted}
    assert "gradient.jpg" in accepted_names
    assert accepted_names & {"white_1.jpg", "white_2.jpg"}
    assert len(reads) == 3


def test_quarter_sampling_stops_when_quarter_is_exhausted(tmp_path: Path) -> None:
    """A quarter with fewer photos than the cap ends early instead of looping forever."""
    images = [
        _raw(tmp_path, "white_1.jpg", _tiny_jpeg(), 1, 5),
        _raw(tmp_path, "white_2.jpg", _tiny_jpeg(), 2, 5),
    ]
    result = check_and_process_images(images, _db_config(tmp_path, max_images_per_same_quarter=5), landmark_detector=_FIXED_DETECTOR, show_progress=False)
    assert result.summary.checked == 2
    assert result.summary.skipped_by_sampling == 0
    assert result.summary.accepted == 1
    assert result.summary.excluded_by_reason == {"similar_image": 1}


def test_quarter_sampling_checks_undated_photos_always(tmp_path: Path) -> None:
    """Photos without a database date cannot be put into a quarter, so they are never skipped."""
    images = [
        _raw(tmp_path, "white_1.jpg", _tiny_jpeg(), 1, 5),
        _raw(tmp_path, "white_2.jpg", _tiny_jpeg(), 2, 5),
        ImageRaw(path=tmp_path / "undated_1.jpg", db_face_region=(0, 0, 8, 8), image=_tiny_jpeg()),
        ImageRaw(path=tmp_path / "undated_2.jpg", db_face_region=(0, 0, 8, 8), image=_tiny_jpeg()),
    ]
    for img in images[2:]:
        (tmp_path / img.path.name).write_bytes(_tiny_jpeg())

    result = check_and_process_images(images, _db_config(tmp_path, max_images_per_same_quarter=1), landmark_detector=_FIXED_DETECTOR, show_progress=False)
    assert result.summary.checked == 3
    assert result.summary.skipped_by_sampling == 1
    assert result.summary.excluded_by_reason == {"missing_timestamp_data": 2}


def test_quarter_sampling_inactive_in_folder_mode(tmp_path: Path) -> None:
    """Without the database dates there is nothing to sample from, so every photo is checked."""
    images = [
        _raw(tmp_path, "white_1.jpg", _tiny_jpeg(), 1, 5),
        _raw(tmp_path, "white_2.jpg", _tiny_jpeg(), 2, 5),
        _raw(tmp_path, "white_3.jpg", _tiny_jpeg(), 3, 5),
    ]
    cfg = _db_config(tmp_path, max_images_per_same_quarter=1).model_copy(
        update={"paths": PathsConfig(input_source="folder", input_dir=tmp_path, output_dir=tmp_path)}
    )
    result = check_and_process_images(images, cfg, landmark_detector=_FIXED_DETECTOR, show_progress=False)
    assert result.summary.checked == 3
    assert result.summary.skipped_by_sampling == 0
    # Folder mode still caps afterwards: the photo 2 days later is no near-duplicate,
    # so it survives the QA stage and only the quarter limit drops it.
    assert result.summary.excluded_by_reason == {"similar_image": 1, "max_images_per_same_quarter_reached": 1}


def test_quarter_sampler_refill_overfetches_in_pool_order() -> None:
    """
    next_batch(min_batch=...) pulls extra candidates round-robin across open quarters
    while keeping each quarter's candidates contiguous and high-rated photos first.
    """
    from face_movie.check_images.check_images import _QuarterSampler

    images = [
        # Q1 2010: one 5-star and four unrated photos
        ImageRaw(path=Path("q1_r5.jpg"), db_creation_date=datetime(2010, 1, 1), db_rating=5),
        *[ImageRaw(path=Path(f"q1_u{i}.jpg"), db_creation_date=datetime(2010, 1, 2 + i), db_rating=0) for i in range(4)],
        # Q2 2010: two unrated photos
        ImageRaw(path=Path("q2_u0.jpg"), db_creation_date=datetime(2010, 4, 1), db_rating=0),
        ImageRaw(path=Path("q2_u1.jpg"), db_creation_date=datetime(2010, 4, 2), db_rating=0),
    ]
    cfg = FaceMovieConfig(
        person=PersonConfig(name=PERSON),
        quality=QualityConfig(max_images_per_same_quarter=1, sampling_seed=7),
    )
    sampler = _QuarterSampler(images, cfg)

    # Round 0 (min_batch=0): exact minimum (1 per quarter).
    round0 = sampler.next_batch(min_batch=0)
    assert len(round0) == 2
    assert round0[0].path.name == "q1_r5.jpg"
    assert round0[1].path.name.startswith("q2_")

    # Simulate both quarters still open on refill with min_batch=4.
    refill = sampler.next_batch(min_batch=4)
    assert len(refill) == 4
    q1_names = [i.path.name for i in refill if i.path.name.startswith("q1_")]
    q2_names = [i.path.name for i in refill if i.path.name.startswith("q2_")]
    assert len(q1_names) == 3
    assert len(q2_names) == 1
    # Q1 items stay contiguous ahead of Q2 items.
    assert [i.path.name for i in refill] == q1_names + q2_names

    # Asking for more than remains drains cleanly.
    tail = sampler.next_batch(min_batch=10)
    assert len(tail) == 1
    assert tail[0].path.name.startswith("q1_")
    assert sampler.next_batch(min_batch=10) == []


def test_refill_skips_surplus_candidates_and_reuses_executor(tmp_path: Path, monkeypatch) -> None:
    """
    With multiple workers, refill rounds over-fetch to fill cores, reuse one
    ProcessPoolExecutor across all rounds, and skip surplus results once a quarter is full.
    """
    from face_movie.check_images import check_images as ci

    created: list[int] = []
    shutdowns: list[int] = []
    seen_batches: list[list[str]] = []

    class _FakeExecutor:
        def __init__(self, max_workers, initializer=None, initargs=()):  # noqa: ANN001, ARG002
            created.append(max_workers)

        def shutdown(self, cancel_futures=False):  # noqa: ANN001, ARG002
            shutdowns.append(1)

    def _fake_stage_checks(
        images, config, target_norm, target_eye_px, landmark_detector, workers, show_progress, progress_desc="", executor=None  # noqa: ANN001, ARG001
    ):
        seen_batches.append([i.path.name for i in images])
        results = []
        for img in images:
            if img.path.name == "dup_r5.jpg":
                # Fails landmarks so round 0 leaves Q1 open and triggers refill 1.
                results.append(
                    {
                        "status": "excluded",
                        "person_matched": True,
                        "reason_code": "landmarks_not_found",
                        "reason_message": "no landmarks",
                        "details": {},
                    }
                )
            else:
                results.append(
                    {
                        "status": "candidate",
                        "person_matched": True,
                        "image_resolution": (8, 8),
                        "face_region": (0, 0, 8, 8),
                        "face_resolution": (8, 8),
                        "person_name": PERSON,
                        "region_source": "digikam_db",
                        "creation_date": img.db_creation_date,
                        "date_source": "digikam_db",
                        "exif_orientation": 1,
                        "landmarks": {
                            "left_eye": [2.0, 3.0],
                            "right_eye": [6.0, 3.0],
                            "nose_tip": [4.0, 5.0],
                            "mouth_left": [3.0, 6.5],
                            "mouth_right": [5.0, 6.5],
                            "mouth_center": [4.0, 6.5],
                        },
                        "face_oval": None,
                        "fingerprint": None,
                        "upscale_factor": 1.0,
                        "blur_score": None,
                        "inter_ocular_px": 4.0,
                        "roll_deg": 0.0,
                        "yaw_ratio": 0.0,
                    }
                )
        return results

    monkeypatch.setattr(ci, "ProcessPoolExecutor", _FakeExecutor)
    monkeypatch.setattr(ci, "ensure_landmark_model", lambda path: None)
    monkeypatch.setattr(ci, "_run_stage_checks", _fake_stage_checks)

    jpeg = _tiny_jpeg()
    images = [
        _raw(tmp_path, "dup_r5.jpg", jpeg, 1, 5),
        _raw(tmp_path, "ok_r4.jpg", jpeg, 2, 4),
        *[_raw(tmp_path, f"extra_{i}.jpg", jpeg, 3 + i, 0) for i in range(5)],
    ]
    cfg = _db_config(tmp_path, max_images_per_same_quarter=2, skip_similar_images=False).model_copy(
        update={"performance": PerformanceConfig(cpu_workers=4)}
    )
    result = check_and_process_images(images, cfg, landmark_detector=None, show_progress=False)

    assert len(seen_batches) == 2
    assert set(seen_batches[0]) == {"dup_r5.jpg", "ok_r4.jpg"}
    # Refill over-fetches up to workers=4 from the remaining unrated pool.
    assert len(seen_batches[1]) == 4
    # Only one pool was created across both rounds and cleanly shut down once.
    assert created == [4]
    assert shutdowns == [1]
    # 4-star photo plus the first unrated refill photo win; surplus candidates are skipped.
    assert [img.path.name for img in result.accepted] == ["ok_r4.jpg", seen_batches[1][0]]
    assert result.summary.accepted == 2
    assert result.summary.excluded_by_reason == {"landmarks_not_found": 1}
    assert result.summary.checked == 6
    assert result.summary.skipped_by_sampling == 1
