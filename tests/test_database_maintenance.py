import sqlite3

import pytest

from cortex.utils.database import backup_database, restore_database, validate_database


def make_database(path, value):
    with sqlite3.connect(path) as database:
        database.execute("CREATE TABLE sample (value TEXT NOT NULL)")
        database.execute("INSERT INTO sample VALUES (?)", (value,))


def test_backup_and_restore_validate_and_preserve_data(tmp_path):
    source = tmp_path / "source.sqlite3"
    destination = tmp_path / "backup.sqlite3"
    live = tmp_path / "live.sqlite3"
    make_database(source, "backup value")
    make_database(live, "live value")

    assert backup_database(source, destination) == destination
    validate_database(destination)
    assert restore_database(destination, live) == live

    with sqlite3.connect(live) as database:
        assert database.execute("SELECT value FROM sample").fetchone()[0] == "backup value"


def test_restore_rejects_invalid_source_and_open_wal(tmp_path):
    invalid = tmp_path / "invalid.sqlite3"
    invalid.write_text("not a database", encoding="utf-8")
    destination = tmp_path / "live.sqlite3"
    make_database(destination, "current")
    source = tmp_path / "valid.sqlite3"
    make_database(source, "backup")

    with pytest.raises(sqlite3.DatabaseError):
        restore_database(invalid, destination)

    (tmp_path / "live.sqlite3-wal").touch()
    with pytest.raises(RuntimeError, match="Close Cortex"):
        restore_database(source, destination)


def test_backup_rejects_same_source_and_destination(tmp_path):
    database = tmp_path / "same.sqlite3"
    make_database(database, "value")

    with pytest.raises(ValueError):
        backup_database(database, database)
