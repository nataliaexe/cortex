"""SQLite backup and restore helpers."""

from __future__ import annotations

import sqlite3
from contextlib import closing
from pathlib import Path


def backup_database(source: Path, destination: Path) -> Path:
    source = source.expanduser().resolve()
    destination = destination.expanduser().resolve()
    if source == destination:
        raise ValueError("Backup destination must differ from the database path")
    if not source.is_file():
        raise FileNotFoundError(source)

    destination.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(f"{source.as_uri()}?mode=ro", uri=True)) as source_db:
        with closing(sqlite3.connect(destination)) as destination_db:
            source_db.backup(destination_db)
            result = destination_db.execute("PRAGMA integrity_check").fetchone()
            if not result or result[0] != "ok":
                raise sqlite3.DatabaseError("Backup failed integrity check")
    return destination


def validate_database(path: Path) -> None:
    path = path.expanduser().resolve()
    if not path.is_file():
        raise FileNotFoundError(path)
    with closing(sqlite3.connect(f"{path.as_uri()}?mode=ro", uri=True)) as database:
        result = database.execute("PRAGMA integrity_check").fetchone()
        tables = database.execute(
            "SELECT COUNT(*) FROM sqlite_master WHERE type = 'table'"
        ).fetchone()
    if not result or result[0] != "ok" or not tables or tables[0] == 0:
        raise sqlite3.DatabaseError("File is not a valid Cortex SQLite database")


def restore_database(source: Path, destination: Path) -> Path:
    source = source.expanduser().resolve()
    destination = destination.expanduser().resolve()
    if source == destination:
        raise ValueError("Restore source must differ from the database path")
    validate_database(source)

    destination.parent.mkdir(parents=True, exist_ok=True)
    staged = destination.with_name(f".{destination.name}.restore.tmp")
    staged.unlink(missing_ok=True)
    try:
        with closing(sqlite3.connect(f"{source.as_uri()}?mode=ro", uri=True)) as source_db:
            with closing(sqlite3.connect(staged)) as staged_db:
                source_db.backup(staged_db)
                result = staged_db.execute("PRAGMA integrity_check").fetchone()
                if not result or result[0] != "ok":
                    raise sqlite3.DatabaseError("Restore copy failed integrity check")
        destination_wal = Path(f"{destination}-wal")
        destination_shm = Path(f"{destination}-shm")
        if destination_wal.exists() or destination_shm.exists():
            raise RuntimeError("Close Cortex before restoring its database")
        staged.replace(destination)
    finally:
        staged.unlink(missing_ok=True)
    return destination
