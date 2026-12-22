"""SQLModel schema definitions and structural validation for a digiKam SQLite database.

The models mirror only the tables and columns face-movie reads from digiKam's ``digikam4.db``.
They are never used to create tables; they are the single source of truth for the
"does this database have the shape we expect?" check.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

from sqlmodel import Field, SQLModel


class DigiKamDatabaseError(ValueError):
    """Raised when the configured database is missing, unreadable, or has an unexpected shape."""


class AlbumRootRow(SQLModel, table=True):
    """digiKam ``AlbumRoots``: where the photo library lives on disk."""

    __tablename__ = "AlbumRoots"

    id: int | None = Field(default=None, primary_key=True)
    identifier: str | None = None
    specificPath: str | None = None


class AlbumRow(SQLModel, table=True):
    """digiKam ``Albums``: one row per album folder."""

    __tablename__ = "Albums"

    id: int | None = Field(default=None, primary_key=True)
    albumRoot: int | None = None
    relativePath: str | None = None


class ImageRow(SQLModel, table=True):
    """digiKam ``Images``: one row per media file."""

    __tablename__ = "Images"

    id: int | None = Field(default=None, primary_key=True)
    name: str | None = None
    album: int | None = None
    status: int | None = None
    category: int | None = None


class ImageInformationRow(SQLModel, table=True):
    """digiKam ``ImageInformation``: technical image data, rating, and capture date."""

    __tablename__ = "ImageInformation"

    imageid: int | None = Field(default=None, primary_key=True)
    rating: int | None = None
    creationDate: str | None = None
    orientation: int | None = None
    width: int | None = None
    height: int | None = None


class TagRow(SQLModel, table=True):
    """digiKam ``Tags``: the tag hierarchy, including person tags."""

    __tablename__ = "Tags"

    id: int | None = Field(default=None, primary_key=True)
    pid: int | None = None
    name: str | None = None


class ImageTagRow(SQLModel, table=True):
    """digiKam ``ImageTags``: confirmed (manual) tag-to-image assignments."""

    __tablename__ = "ImageTags"

    imageid: int | None = Field(default=None, primary_key=True)
    tagid: int | None = Field(default=None, primary_key=True)


class ImageTagPropertyRow(SQLModel, table=True):
    """digiKam ``ImageTagProperties``: per-tag face regions (``tagRegion``, ``ignoredFace``, ...)."""

    __tablename__ = "ImageTagProperties"

    imageid: int | None = Field(default=None, primary_key=True)
    tagid: int | None = Field(default=None, primary_key=True)
    property: str | None = Field(default=None, primary_key=True)
    value: str | None = None


SCHEMA_MODELS: tuple[type[SQLModel], ...] = (
    AlbumRootRow,
    AlbumRow,
    ImageRow,
    ImageInformationRow,
    TagRow,
    ImageTagRow,
    ImageTagPropertyRow,
)


def expected_schema() -> dict[str, set[str]]:
    """Return the required table names and their required columns, taken from the SQLModel tables."""
    return {model.__tablename__: {column.name for column in model.__table__.columns} for model in SCHEMA_MODELS}


def read_table_columns(db_path: Path) -> dict[str, set[str]]:
    """Read table/column names from a SQLite file using a strictly read-only connection."""
    uri = f"file:{Path(db_path).resolve()}?mode=ro"
    try:
        conn = sqlite3.connect(uri, uri=True, timeout=5.0)
    except sqlite3.Error as exc:
        raise DigiKamDatabaseError(f"Could not open '{db_path}' in read-only mode: {exc}") from exc
    try:
        tables = conn.execute("SELECT name FROM sqlite_master WHERE type IN ('table', 'view')").fetchall()
        result: dict[str, set[str]] = {}
        for (name,) in tables:
            cols = conn.execute(f'PRAGMA table_info("{name}")').fetchall()
            result[name] = {row[1] for row in cols}
        return result
    except sqlite3.Error as exc:
        raise DigiKamDatabaseError(f"'{db_path}' is not a readable SQLite database: {exc}") from exc
    finally:
        conn.close()


def validate_digikam_database(db_path: Path) -> None:
    """
    Check that the database file exists and contains the digiKam tables and columns face-movie needs.

    Raises DigiKamDatabaseError listing every missing table or column.
    """
    if not db_path.is_file():
        raise DigiKamDatabaseError(f"digiKam database not found: '{db_path}'")

    found = read_table_columns(db_path)
    missing_tables: list[str] = []
    missing_columns: list[str] = []

    for table, required_columns in expected_schema().items():
        if table not in found:
            missing_tables.append(table)
            continue
        for column in sorted(required_columns - found[table]):
            missing_columns.append(f"{table}.{column}")

    if missing_tables or missing_columns:
        details = ", ".join(
            [f"table '{t}'" for t in missing_tables] + [f"column '{c}'" for c in missing_columns]
        )
        raise DigiKamDatabaseError(
            f"'{db_path}' does not look like a digiKam database. Missing: {details}. "
            "Expected the digiKam 5.x schema (AlbumRoots, Albums, Images, ImageInformation, Tags, ImageTags, ImageTagProperties)."
        )
