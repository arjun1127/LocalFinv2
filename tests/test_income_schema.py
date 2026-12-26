import sqlite3

import pytest

from localfin.db.migrations import CURRENT_VERSION, run_migrations


def make_database() -> sqlite3.Connection:
    connection = sqlite3.connect(":memory:")
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    run_migrations(connection)
    return connection


def seed_references(
    connection: sqlite3.Connection,
    *,
    account_currency: str = "INR",
    category_type: str = "income",
) -> None:
    connection.execute(
        """
        INSERT INTO accounts (
            id, name, account_type, currency,
            opening_balance, is_active, created_at
        )
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        (
            "account-001",
            "Main Bank",
            "bank",
            account_currency,
            100000,
            1,
            "2026-12-01T10:00:00+00:00",
        ),
    )

    connection.execute(
        """
        INSERT INTO categories (
            id, name, category_type, is_system
        )
        VALUES (?, ?, ?, ?)
        """,
        ("category-001", "Salary", category_type, 0),
    )

    connection.execute(
        """
        INSERT INTO income_sources (
            id, name, source_type, description,
            is_active, created_at
        )
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        (
            "source-001",
            "Example Employer",
            "employment",
            "",
            1,
            "2026-12-01T10:00:00+00:00",
        ),
    )


def insert_schedule(
    connection: sqlite3.Connection,
    *,
    schedule_id: str = "schedule-001",
    frequency: str = "monthly",
    interval_count: int = 1,
    expected_amount: int = 5000000,
    currency: str = "INR",
    category_id: str = "category-001",
    account_id: str = "account-001",
    start_date: str = "2026-12-01",
    end_date: str | None = None,
) -> None:
    connection.execute(
        """
        INSERT INTO income_schedules (
            id,
            income_source_id,
            name,
            frequency,
            interval_count,
            expected_amount,
            currency,
            category_id,
            receiving_account_id,
            start_date,
            end_date,
            is_active,
            created_at
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            schedule_id,
            "source-001",
            "Monthly Salary",
            frequency,
            interval_count,
            expected_amount,
            currency,
            category_id,
            account_id,
            start_date,
            end_date,
            1,
            "2026-12-01T10:00:00+00:00",
        ),
    )


def insert_occurrence(
    connection: sqlite3.Connection,
    *,
    occurrence_id: str = "occurrence-001",
    schedule_id: str = "schedule-001",
    due_date: str = "2026-12-31",
    expected_amount: int = 5000000,
    currency: str = "INR",
) -> None:
    connection.execute(
        """
        INSERT INTO income_occurrences (
            id,
            schedule_id,
            due_date,
            expected_amount,
            currency,
            state,
            created_at
        )
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        (
            occurrence_id,
            schedule_id,
            due_date,
            expected_amount,
            currency,
            "open",
            "2026-12-01T10:00:00+00:00",
        ),
    )


def test_migration_5_creates_income_tables():
    connection = make_database()

    try:
        tables = {
            row["name"]
            for row in connection.execute(
                """
                SELECT name
                FROM sqlite_master
                WHERE type = 'table'
                """
            )
        }

        assert {
            "income_sources",
            "income_schedules",
            "income_occurrences",
        }.issubset(tables)

    finally:
        connection.close()


def test_migration_5_adds_income_transaction_columns():
    connection = make_database()

    try:
        columns = {
            row["name"] for row in connection.execute("PRAGMA table_info(transactions)")
        }

        assert "income_source_id" in columns
        assert "income_occurrence_id" in columns

    finally:
        connection.close()


def test_migration_5_is_idempotent():
    connection = make_database()

    try:
        run_migrations(connection)

        version = connection.execute("PRAGMA user_version").fetchone()[0]

        assert version == CURRENT_VERSION
        assert version >= 5

    finally:
        connection.close()


def test_income_schedule_requires_income_category():
    connection = make_database()

    try:
        seed_references(connection, category_type="expense")

        with pytest.raises(
            sqlite3.IntegrityError,
            match="Invalid income schedule",
        ):
            insert_schedule(connection)

    finally:
        connection.close()


def test_income_schedule_currency_must_match_receiving_account():
    connection = make_database()

    try:
        seed_references(connection)

        with pytest.raises(
            sqlite3.IntegrityError,
            match="currency",
        ):
            insert_schedule(connection, currency="JPY")

    finally:
        connection.close()


def test_income_occurrence_must_match_schedule_snapshot():
    connection = make_database()

    try:
        seed_references(connection)
        insert_schedule(connection)

        with pytest.raises(
            sqlite3.IntegrityError,
            match="does not match",
        ):
            insert_occurrence(
                connection,
                expected_amount=4000000,
            )

    finally:
        connection.close()


def test_income_occurrences_are_unique_per_schedule_and_date():
    connection = make_database()

    try:
        seed_references(connection)
        insert_schedule(connection)
        insert_occurrence(connection)

        with pytest.raises(sqlite3.IntegrityError):
            insert_occurrence(
                connection,
                occurrence_id="occurrence-002",
            )

    finally:
        connection.close()


def test_valid_income_transaction_can_link_to_occurrence():
    connection = make_database()

    try:
        seed_references(connection)
        insert_schedule(connection)
        insert_occurrence(connection)

        connection.execute(
            """
            INSERT INTO transactions (
                id,
                account_id,
                category_id,
                transaction_type,
                amount,
                currency,
                description,
                transaction_date,
                created_at,
                income_source_id,
                income_occurrence_id
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                "transaction-001",
                "account-001",
                "category-001",
                "income",
                3000000,
                "INR",
                "Partial salary payment",
                "2026-12-31",
                "2026-12-31T10:00:00+00:00",
                "source-001",
                "occurrence-001",
            ),
        )

        count = connection.execute("SELECT COUNT(*) FROM transactions").fetchone()[0]

        assert count == 1

    finally:
        connection.close()


def test_non_income_transaction_cannot_reference_income_source():
    connection = make_database()

    try:
        seed_references(connection)

        with pytest.raises(
            sqlite3.IntegrityError,
            match="Invalid income transaction",
        ):
            connection.execute(
                """
                INSERT INTO transactions (
                    id,
                    account_id,
                    category_id,
                    transaction_type,
                    amount,
                    currency,
                    description,
                    transaction_date,
                    created_at,
                    income_source_id
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    "transaction-001",
                    "account-001",
                    None,
                    "expense",
                    10000,
                    "INR",
                    "Groceries",
                    "2026-12-31",
                    "2026-12-31T10:00:00+00:00",
                    "source-001",
                ),
            )

    finally:
        connection.close()


def test_income_occurrence_must_match_source_and_category():
    connection = make_database()

    try:
        seed_references(connection)
        insert_schedule(connection)
        insert_occurrence(connection)

        connection.execute(
            """
            INSERT INTO income_sources (
                id, name, source_type, description,
                is_active, created_at
            )
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                "source-002",
                "Another Employer",
                "employment",
                "",
                1,
                "2026-12-01T10:00:00+00:00",
            ),
        )

        with pytest.raises(
            sqlite3.IntegrityError,
            match="Invalid income transaction",
        ):
            connection.execute(
                """
                INSERT INTO transactions (
                    id,
                    account_id,
                    category_id,
                    transaction_type,
                    amount,
                    currency,
                    description,
                    transaction_date,
                    created_at,
                    income_source_id,
                    income_occurrence_id
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    "transaction-001",
                    "account-001",
                    "category-001",
                    "income",
                    3000000,
                    "INR",
                    "Salary",
                    "2026-12-31",
                    "2026-12-31T10:00:00+00:00",
                    "source-002",
                    "occurrence-001",
                ),
            )

    finally:
        connection.close()


def test_income_occurrence_snapshot_cannot_be_modified():
    connection = make_database()

    try:
        seed_references(connection)
        insert_schedule(connection)
        insert_occurrence(connection)

        with pytest.raises(
            sqlite3.IntegrityError,
            match="snapshots are immutable",
        ):
            connection.execute(
                """
                UPDATE income_occurrences
                SET expected_amount = 6000000
                WHERE id = 'occurrence-001'
                """
            )

    finally:
        connection.close()


def test_income_occurrence_state_can_be_updated():
    connection = make_database()

    try:
        seed_references(connection)
        insert_schedule(connection)
        insert_occurrence(connection)

        connection.execute(
            """
            UPDATE income_occurrences
            SET state = 'skipped'
            WHERE id = 'occurrence-001'
            """
        )

        state = connection.execute(
            """
            SELECT state
            FROM income_occurrences
            WHERE id = 'occurrence-001'
            """
        ).fetchone()["state"]

        assert state == "skipped"

    finally:
        connection.close()


def test_schedule_currency_cannot_change_after_occurrences():
    connection = make_database()

    try:
        seed_references(connection)
        insert_schedule(connection)
        insert_occurrence(connection)

        with pytest.raises(
            sqlite3.IntegrityError,
            match="currency change",
        ):
            connection.execute(
                """
                UPDATE income_schedules
                SET currency = 'JPY'
                WHERE id = 'schedule-001'
                """
            )

    finally:
        connection.close()


def test_schedule_can_deactivate_when_source_or_account_inactive():
    connection = make_database()

    try:
        seed_references(connection)
        insert_schedule(connection)

        connection.execute("UPDATE accounts SET is_active = 0 WHERE id = 'account-001'")
        connection.execute(
            "UPDATE income_sources SET is_active = 0 WHERE id = 'source-001'"
        )

        connection.execute(
            """
            UPDATE income_schedules
            SET is_active = 0
            WHERE id = 'schedule-001'
            """
        )

        is_active = connection.execute(
            "SELECT is_active FROM income_schedules WHERE id = 'schedule-001'"
        ).fetchone()["is_active"]

        assert is_active == 0

    finally:
        connection.close()


def test_active_schedule_cannot_use_inactive_source_or_account():
    connection = make_database()

    try:
        seed_references(connection)
        insert_schedule(connection)

        connection.execute("UPDATE accounts SET is_active = 0 WHERE id = 'account-001'")

        with pytest.raises(
            sqlite3.IntegrityError,
            match="Invalid income schedule",
        ):
            connection.execute(
                """
                UPDATE income_schedules
                SET name = 'Updated Salary'
                WHERE id = 'schedule-001'
                """
            )

        connection.execute("UPDATE accounts SET is_active = 1 WHERE id = 'account-001'")
        connection.execute(
            "UPDATE income_sources SET is_active = 0 WHERE id = 'source-001'"
        )

        with pytest.raises(
            sqlite3.IntegrityError,
            match="Invalid income schedule",
        ):
            connection.execute(
                """
                UPDATE income_schedules
                SET name = 'Updated Salary'
                WHERE id = 'schedule-001'
                """
            )

    finally:
        connection.close()
