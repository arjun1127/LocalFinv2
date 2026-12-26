import sqlite3

import pytest

from localfin.db import database
from localfin.db.database import (
    get_connection,
    get_database_info,
    initialize_database,
)
from localfin.db.migrations import run_migrations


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

    assert info["version"] == 7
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

    assert info["version"] == 7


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


def _migrated_memory_db() -> sqlite3.Connection:
    connection = sqlite3.connect(":memory:")
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    run_migrations(connection)
    return connection


def test_transaction_lineage_columns_exist():
    connection = _migrated_memory_db()

    try:
        columns = {
            row["name"] for row in connection.execute("PRAGMA table_info(transactions)")
        }
        assert "reversal_of_id" in columns
        assert "corrects_transaction_id" in columns
    finally:
        connection.close()


def test_transaction_audit_schema_exists():
    connection = _migrated_memory_db()

    try:
        columns = {
            row["name"]
            for row in connection.execute("PRAGMA table_info(transaction_audit)")
        }
        assert {
            "id",
            "transaction_id",
            "event_type",
            "related_transaction_id",
            "reason",
            "snapshot_json",
            "created_at",
        }.issubset(columns)
    finally:
        connection.close()


def test_transaction_audit_is_append_only():
    connection = _migrated_memory_db()

    try:
        connection.execute(
            """
            INSERT INTO accounts (id, name, account_type, currency)
            VALUES ('acc-1', 'Main Bank', 'bank', 'INR')
            """
        )
        connection.execute(
            """
            INSERT INTO transactions (
                id, account_id, transaction_type, amount, currency, transaction_date
            )
            VALUES ('tx-1', 'acc-1', 'expense', 200000, 'INR', '2026-12-18')
            """
        )
        connection.execute(
            """
            INSERT INTO transaction_audit (
                id, transaction_id, event_type, reason, snapshot_json
            )
            VALUES ('aud-1', 'tx-1', 'created', 'Initial entry', '{}')
            """
        )

        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                "UPDATE transaction_audit SET reason = 'Tampered' WHERE id = 'aud-1'"
            )

        with pytest.raises(sqlite3.IntegrityError):
            connection.execute("DELETE FROM transaction_audit WHERE id = 'aud-1'")

        with pytest.raises(sqlite3.IntegrityError):
            connection.execute("DELETE FROM transactions WHERE id = 'tx-1'")
    finally:
        connection.close()


def test_transaction_lineage_constraints_enforced():
    connection = _migrated_memory_db()

    try:
        connection.execute(
            """
            INSERT INTO accounts (id, name, account_type, currency)
            VALUES ('acc-1', 'Main Bank', 'bank', 'INR')
            """
        )
        connection.execute(
            """
            INSERT INTO transactions (
                id, account_id, transaction_type, amount, currency, transaction_date
            )
            VALUES ('tx-1', 'acc-1', 'expense', 200000, 'INR', '2026-12-18')
            """
        )

        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                """
                INSERT INTO transactions (
                    id, account_id, transaction_type, amount, currency,
                    transaction_date, reversal_of_id
                )
                VALUES ('tx-self', 'acc-1', 'income', 200000, 'INR', '2026-12-18', 'tx-self')
                """
            )

        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                """
                INSERT INTO transactions (
                    id, account_id, transaction_type, amount, currency,
                    transaction_date, reversal_of_id, corrects_transaction_id
                )
                VALUES (
                    'tx-both', 'acc-1', 'income', 200000, 'INR',
                    '2026-12-18', 'tx-1', 'tx-1'
                )
                """
            )

        connection.execute(
            """
            INSERT INTO transactions (
                id, account_id, transaction_type, amount, currency,
                transaction_date, reversal_of_id
            )
            VALUES ('tx-rev-1', 'acc-1', 'income', 200000, 'INR', '2026-12-18', 'tx-1')
            """
        )

        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                """
                INSERT INTO transactions (
                    id, account_id, transaction_type, amount, currency,
                    transaction_date, reversal_of_id
                )
                VALUES ('tx-rev-2', 'acc-1', 'income', 200000, 'INR', '2026-12-18', 'tx-1')
                """
            )

        connection.execute(
            """
            INSERT INTO transactions (
                id, account_id, transaction_type, amount, currency,
                transaction_date, corrects_transaction_id
            )
            VALUES ('tx-cor-1', 'acc-1', 'expense', 150000, 'INR', '2026-12-18', 'tx-1')
            """
        )

        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                """
                INSERT INTO transactions (
                    id, account_id, transaction_type, amount, currency,
                    transaction_date, corrects_transaction_id
                )
                VALUES ('tx-cor-2', 'acc-1', 'expense', 120000, 'INR', '2026-12-18', 'tx-1')
                """
            )
    finally:
        connection.close()


def test_migration_4_protection_triggers_exist():
    connection = _migrated_memory_db()

    try:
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
        assert {
            "protect_transactions_update",
            "protect_transactions_delete",
            "protect_account_financial_history",
            "protect_category_type",
        }.issubset(triggers)
    finally:
        connection.close()
