"""Temporary local copy of the digiKam database, used to keep reads off the live file.

digiKam itself may have the database open at the same time, so face-movie never queries
the original file while it processes thousands of photos. Instead the database is copied
once with SQLite's online backup API (which works from a read-only source connection) and
all queries run against that private copy, which is deleted again afterwards.
"""

from __future__ import annotations

import logging
import shutil
import sqlite3
from contextlib import contextmanager
from pathlib import Path

from face_movie.read_images.digikam_schema import DigiKamDatabaseError

logger = logging.getLogger(__name__)

TEMP_DB_DIRNAME = "digikam_db_temp"
TEMP_DB_FILENAME = "digikam4.db"


def ensure_empty_temp_dir(temp_dir: Path) -> None:
    """Remove an existing temp directory so the copy always starts from an empty folder."""
    if temp_dir.exists():
        if not temp_dir.is_dir():
            raise DigiKamDatabaseError(f"Temp path '{temp_dir}' exists but is not a directory.")
        shutil.rmtree(temp_dir)
    temp_dir.mkdir(parents=True, exist_ok=True)


def copy_digikam_database(db_path: Path, temp_dir: Path) -> Path:
    """
    Copy the digiKam SQLite database into 'temp_dir' with the SQLite backup API.

    The source is opened strictly read-only, so digiKam can keep using its own database
    meanwhile. Raises DigiKamDatabaseError when the copy cannot be produced.
    """
    if not db_path.is_file():
        raise DigiKamDatabaseError(f"digiKam database not found: '{db_path}'")

    ensure_empty_temp_dir(temp_dir)
    target = temp_dir / TEMP_DB_FILENAME

    try:
        source = sqlite3.connect(f"file:{db_path.resolve()}?mode=ro", uri=True, timeout=10.0)
    except sqlite3.Error as exc:
        raise DigiKamDatabaseError(f"Could not open '{db_path}' in read-only mode: {exc}") from exc
    try:
        try:
            destination = sqlite3.connect(str(target))
        except sqlite3.Error as exc:
            raise DigiKamDatabaseError(f"Could not create database copy '{target}': {exc}") from exc
        try:
            source.backup(destination)
        except sqlite3.Error as exc:
            raise DigiKamDatabaseError(f"Could not copy '{db_path}' to '{target}': {exc}") from exc
        destination.close()
    finally:
        source.close()

    if not target.is_file() or target.stat().st_size == 0:
        raise DigiKamDatabaseError(f"Database copy '{target}' could not be created.")

    return target


@contextmanager
def temporary_digikam_database(db_path: Path, temp_dir: Path):
    """
    Yield a private copy of the digiKam database and delete it again.

    The copy lives in 'temp_dir' (default name: 'digikam4.db'); the directory is emptied
    before the copy and removed again when the block exits, even on errors.
    """
    target = copy_digikam_database(db_path, temp_dir)
    try:
        yield target
    finally:
        try:
            shutil.rmtree(temp_dir)
        except OSError as exc:
            logger.warning("Could not remove temp database directory '%s': %s", temp_dir, exc)


def default_temp_dir(base_dir: Path) -> Path:
    """Return the default temp directory for the database copy: '<base_dir>/digikam_db_temp'."""
    return base_dir / TEMP_DB_DIRNAME
