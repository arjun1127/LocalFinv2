import pytest

from localfin.db import database
from localfin.db.database import (
    get_connection,
    get_database_info,
    initialize_database,
)


@pytest.fixture(autouse=True)
def temporary_database(tmp_path, monkeypatch):
    """Use an isolated temporary database for every test."""

    test_db = tmp_path / "finance.db"

    monkeypatch.setattr(
        database,
        "get_database_path",
        lambda: test_db,
    )

    monkeypatch.setattr(
        database,
        "initialize_directories",
        lambda: None,
    )


def test_database_initialization():
    initialize_database()

    info = get_database_info()

    assert info["version"] == 2
    assert info["sqlite_version"] is not None
    assert info["path"].endswith("finance.db")


def test_required_tables_exist():
    initialize_database()

    with get_connection() as connection:
        tables = connection.execute(
            """
            SELECT name
            FROM sqlite_master
            WHERE type = 'table'
            """
        ).fetchall()

    table_names = {row["name"] for row in tables}

    assert "accounts" in table_names
    assert "categories" in table_names
    assert "transactions" in table_names


def test_foreign_keys_enabled():
    with get_connection() as connection:
        result = connection.execute("PRAGMA foreign_keys").fetchone()[0]

    assert result == 1


def test_database_migration_is_idempotent():
    """Running initialization twice must not recreate tables."""

    initialize_database()
    initialize_database()

    info = get_database_info()

    assert info["version"] == 2


def test_database_file_created():
    initialize_database()

    assert database.get_database_path().exists()


def test_destination_account_column_exists(tmp_path, monkeypatch):
    monkeypatch.setattr(
        database,
        "get_database_path",
        lambda: tmp_path / "finance.db",
    )
    monkeypatch.setattr(
        database,
        "initialize_directories",
        lambda: None,
    )

    database.initialize_database()

    with database.get_connection() as connection:
        columns = {
            row["name"] for row in connection.execute("PRAGMA table_info(transactions)")
        }

    assert "destination_account_id" in columns


def test_transfer_integrity_triggers_exist(tmp_path, monkeypatch):
    monkeypatch.setattr(
        database,
        "get_database_path",
        lambda: tmp_path / "finance.db",
    )
    monkeypatch.setattr(
        database,
        "initialize_directories",
        lambda: None,
    )

    database.initialize_database()

    with database.get_connection() as connection:
        triggers = {
            row["name"]
            for row in connection.execute(
                """
                SELECT name
                FROM sqlite_master
                WHERE type = 'trigger'
                """
            )
        }

    assert "validate_transaction_insert" in triggers
    assert "validate_transaction_update" in triggers
