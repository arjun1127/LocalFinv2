import sqlite3

import pytest

from localfin.db.migrations import CURRENT_VERSION, MIGRATIONS, run_migrations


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
    category_type: str = "expense",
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
            5000000,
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
        ("category-001", "Electricity", category_type, 0),
    )


def insert_schedule(
    connection: sqlite3.Connection,
    *,
    schedule_id: str = "expense-schedule-001",
    frequency: str = "monthly",
    interval_count: int = 1,
    expected_amount: int = 1000000,
    currency: str = "INR",
    category_id: str = "category-001",
    account_id: str = "account-001",
    start_date: str = "2027-01-10",
    end_date: str | None = None,
) -> None:
    connection.execute(
        """
        INSERT INTO expense_schedules (
            id,
            name,
            frequency,
            interval_count,
            expected_amount,
            currency,
            category_id,
            paying_account_id,
            start_date,
            end_date,
            is_active,
            created_at
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            schedule_id,
            "Electricity Bill",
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
    occurrence_id: str = "expense-occurrence-001",
    schedule_id: str = "expense-schedule-001",
    due_date: str = "2027-01-10",
    expected_amount: int = 1000000,
    currency: str = "INR",
) -> None:
    connection.execute(
        """
        INSERT INTO expense_occurrences (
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


def test_migration_6_creates_expense_tables():
    connection = make_database()

    try:
        tables = {
            row["name"]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            )
        }
        assert {"expense_schedules", "expense_occurrences"}.issubset(tables)
    finally:
        connection.close()


def test_migration_6_adds_expense_transaction_column():
    connection = make_database()

    try:
        columns = {
            row["name"] for row in connection.execute("PRAGMA table_info(transactions)")
        }
        assert "expense_occurrence_id" in columns
    finally:
        connection.close()


def test_migration_6_is_idempotent():
    connection = make_database()

    try:
        run_migrations(connection)
        version = connection.execute("PRAGMA user_version").fetchone()[0]
        assert version == CURRENT_VERSION
        assert version >= 6
    finally:
        connection.close()


def test_migration_6_upgrades_from_version_5_preserving_data():
    connection = sqlite3.connect(":memory:")
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")

    try:
        for version in range(1, 6):
            MIGRATIONS[version](connection)

        assert connection.execute("PRAGMA user_version").fetchone()[0] == 5

        connection.execute(
            """
            INSERT INTO accounts (
                id, name, account_type, currency,
                opening_balance, is_active, created_at
            )
            VALUES ('acc-1', 'Main Bank', 'bank', 'INR', 500000, 1, '2026-12-01T00:00:00+00:00')
            """
        )
        connection.execute(
            """
            INSERT INTO categories (id, name, category_type, is_system)
            VALUES ('cat-1', 'Salary', 'income', 0)
            """
        )
        connection.execute(
            """
            INSERT INTO transactions (
                id, account_id, category_id, transaction_type, amount,
                currency, description, transaction_date, created_at
            )
            VALUES (
                'tx-1', 'acc-1', 'cat-1', 'income', 100000,
                'INR', 'Existing income', '2026-12-15', '2026-12-15T10:00:00+00:00'
            )
            """
        )

        run_migrations(connection)

        assert (
            connection.execute("PRAGMA user_version").fetchone()[0] == CURRENT_VERSION
        )
        row = connection.execute(
            "SELECT id, amount, expense_occurrence_id FROM transactions WHERE id = 'tx-1'"
        ).fetchone()
        assert row["id"] == "tx-1"
        assert row["amount"] == 100000
        assert row["expense_occurrence_id"] is None
    finally:
        connection.close()


def test_expense_schedule_requires_expense_category():
    connection = make_database()

    try:
        seed_references(connection, category_type="income")

        with pytest.raises(sqlite3.IntegrityError, match="Invalid expense schedule"):
            insert_schedule(connection)
    finally:
        connection.close()


def test_expense_schedule_currency_must_match_paying_account():
    connection = make_database()

    try:
        seed_references(connection)

        with pytest.raises(sqlite3.IntegrityError, match="Invalid expense schedule"):
            insert_schedule(connection, currency="JPY")
    finally:
        connection.close()


def test_expense_occurrence_must_match_schedule_snapshot():
    connection = make_database()

    try:
        seed_references(connection)
        insert_schedule(connection)

        with pytest.raises(sqlite3.IntegrityError, match="does not match"):
            insert_occurrence(connection, expected_amount=900000)
    finally:
        connection.close()


def test_expense_occurrences_are_unique_per_schedule_and_date():
    connection = make_database()

    try:
        seed_references(connection)
        insert_schedule(connection)
        insert_occurrence(connection)

        with pytest.raises(sqlite3.IntegrityError):
            insert_occurrence(connection, occurrence_id="expense-occurrence-002")
    finally:
        connection.close()


def test_valid_multiple_expense_transactions_can_link_to_occurrence():
    connection = make_database()

    try:
        seed_references(connection)
        insert_schedule(connection)
        insert_occurrence(connection)

        for tx_id, amount in (("tx-1", 600000), ("tx-2", 400000)):
            connection.execute(
                """
                INSERT INTO transactions (
                    id, account_id, category_id, transaction_type, amount,
                    currency, description, transaction_date, created_at,
                    expense_occurrence_id
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    tx_id,
                    "account-001",
                    "category-001",
                    "expense",
                    amount,
                    "INR",
                    "Bill installment",
                    "2027-01-10",
                    "2027-01-10T10:00:00+00:00",
                    "expense-occurrence-001",
                ),
            )

        count = connection.execute("SELECT COUNT(*) FROM transactions").fetchone()[0]
        assert count == 2
    finally:
        connection.close()


def test_non_expense_transaction_cannot_reference_expense_occurrence():
    connection = make_database()

    try:
        seed_references(connection)
        insert_schedule(connection)
        insert_occurrence(connection)

        with pytest.raises(sqlite3.IntegrityError, match="Invalid expense transaction"):
            connection.execute(
                """
                INSERT INTO transactions (
                    id, account_id, category_id, transaction_type, amount,
                    currency, description, transaction_date, created_at,
                    expense_occurrence_id
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    "tx-1",
                    "account-001",
                    "category-001",
                    "income",
                    100000,
                    "INR",
                    "Wrong type",
                    "2027-01-10",
                    "2027-01-10T10:00:00+00:00",
                    "expense-occurrence-001",
                ),
            )
    finally:
        connection.close()


def test_expense_occurrence_snapshot_cannot_be_modified():
    connection = make_database()

    try:
        seed_references(connection)
        insert_schedule(connection)
        insert_occurrence(connection)

        with pytest.raises(sqlite3.IntegrityError, match="snapshots are immutable"):
            connection.execute(
                """
                UPDATE expense_occurrences
                SET expected_amount = 1200000
                WHERE id = 'expense-occurrence-001'
                """
            )
    finally:
        connection.close()


def test_expense_occurrence_state_can_be_updated():
    connection = make_database()

    try:
        seed_references(connection)
        insert_schedule(connection)
        insert_occurrence(connection)

        connection.execute(
            """
            UPDATE expense_occurrences
            SET state = 'skipped'
            WHERE id = 'expense-occurrence-001'
            """
        )
        state = connection.execute(
            "SELECT state FROM expense_occurrences WHERE id = 'expense-occurrence-001'"
        ).fetchone()["state"]
        assert state == "skipped"
    finally:
        connection.close()


def test_schedule_can_deactivate_when_account_inactive():
    connection = make_database()

    try:
        seed_references(connection)
        insert_schedule(connection)
        connection.execute("UPDATE accounts SET is_active = 0 WHERE id = 'account-001'")

        connection.execute(
            "UPDATE expense_schedules SET is_active = 0 WHERE id = 'expense-schedule-001'"
        )
        is_active = connection.execute(
            "SELECT is_active FROM expense_schedules WHERE id = 'expense-schedule-001'"
        ).fetchone()["is_active"]
        assert is_active == 0
    finally:
        connection.close()


def test_active_expense_schedule_cannot_use_inactive_account():
    connection = make_database()

    try:
        seed_references(connection)
        insert_schedule(connection)
        connection.execute("UPDATE accounts SET is_active = 0 WHERE id = 'account-001'")

        with pytest.raises(sqlite3.IntegrityError, match="Invalid expense schedule"):
            connection.execute(
                """
                UPDATE expense_schedules
                SET name = 'Updated Bill'
                WHERE id = 'expense-schedule-001'
                """
            )
    finally:
        connection.close()


def test_expense_schedule_locks_category_type_and_account_currency():
    connection = make_database()

    try:
        seed_references(connection)
        insert_schedule(connection)

        with pytest.raises(sqlite3.IntegrityError, match="expense schedules"):
            connection.execute(
                "UPDATE categories SET category_type = 'income' WHERE id = 'category-001'"
            )

        with pytest.raises(sqlite3.IntegrityError, match="expense schedules"):
            connection.execute(
                "UPDATE accounts SET currency = 'JPY' WHERE id = 'account-001'"
            )
    finally:
        connection.close()


def test_expense_schedule_insert_rejects_inactive_account():
    connection = make_database()

    try:
        seed_references(connection)
        connection.execute("UPDATE accounts SET is_active = 0 WHERE id = 'account-001'")

        with pytest.raises(sqlite3.IntegrityError, match="Invalid expense schedule"):
            insert_schedule(connection)
    finally:
        connection.close()


def test_expense_occurrence_insert_validates_bounds_and_once_rule():
    connection = make_database()

    try:
        seed_references(connection)
        insert_schedule(
            connection,
            schedule_id="bounded",
            start_date="2027-01-10",
            end_date="2027-02-10",
        )
        insert_schedule(
            connection,
            schedule_id="once-sched",
            frequency="once",
            start_date="2027-03-15",
        )

        with pytest.raises(sqlite3.IntegrityError, match="does not match"):
            insert_occurrence(
                connection,
                occurrence_id="occ-before",
                schedule_id="bounded",
                due_date="2027-01-09",
            )

        with pytest.raises(sqlite3.IntegrityError, match="does not match"):
            insert_occurrence(
                connection,
                occurrence_id="occ-after",
                schedule_id="bounded",
                due_date="2027-02-11",
            )

        with pytest.raises(sqlite3.IntegrityError, match="does not match"):
            insert_occurrence(
                connection,
                occurrence_id="occ-once-wrong",
                schedule_id="once-sched",
                due_date="2027-03-16",
            )
    finally:
        connection.close()


def test_expense_transaction_insert_rejects_currency_category_and_transfer_mismatches():
    connection = make_database()

    try:
        seed_references(connection)
        insert_schedule(connection)
        insert_occurrence(connection)

        connection.execute(
            """
            INSERT INTO accounts (
                id, name, account_type, currency,
                opening_balance, is_active, created_at
            )
            VALUES ('account-002', 'Savings', 'bank', 'INR', 0, 1, '2026-12-01T10:00:00+00:00')
            """
        )
        connection.execute(
            """
            INSERT INTO categories (id, name, category_type, is_system)
            VALUES ('category-002', 'Internet', 'expense', 0)
            """
        )

        # Wrong currency
        with pytest.raises(sqlite3.IntegrityError, match="Invalid expense transaction"):
            connection.execute(
                """
                INSERT INTO transactions (
                    id, account_id, category_id, transaction_type, amount,
                    currency, description, transaction_date, created_at,
                    expense_occurrence_id
                )
                VALUES (
                    'tx-bad-cur', 'account-001', 'category-001', 'expense', 10000,
                    'JPY', 'Bad currency', '2027-01-10', '2027-01-10T10:00:00+00:00',
                    'expense-occurrence-001'
                )
                """
            )

        # Wrong category
        with pytest.raises(sqlite3.IntegrityError, match="Invalid expense transaction"):
            connection.execute(
                """
                INSERT INTO transactions (
                    id, account_id, category_id, transaction_type, amount,
                    currency, description, transaction_date, created_at,
                    expense_occurrence_id
                )
                VALUES (
                    'tx-bad-cat', 'account-001', 'category-002', 'expense', 10000,
                    'INR', 'Bad category', '2027-01-10', '2027-01-10T10:00:00+00:00',
                    'expense-occurrence-001'
                )
                """
            )

        # Transfer with expense_occurrence_id
        with pytest.raises(sqlite3.IntegrityError, match="Invalid expense transaction"):
            connection.execute(
                """
                INSERT INTO transactions (
                    id, account_id, category_id, destination_account_id,
                    transaction_type, amount, currency, description,
                    transaction_date, created_at, expense_occurrence_id
                )
                VALUES (
                    'tx-bad-xfer', 'account-001', NULL, 'account-002',
                    'transfer', 10000, 'INR', 'Bad transfer',
                    '2027-01-10', '2027-01-10T10:00:00+00:00',
                    'expense-occurrence-001'
                )
                """
            )
    finally:
        connection.close()


def test_expense_foreign_keys_restrict_deletes():
    connection = make_database()

    try:
        seed_references(connection)
        insert_schedule(connection)
        insert_occurrence(connection)
        connection.execute(
            """
            INSERT INTO transactions (
                id, account_id, category_id, transaction_type, amount,
                currency, description, transaction_date, created_at,
                expense_occurrence_id
            )
            VALUES (
                'tx-1', 'account-001', 'category-001', 'expense', 100000,
                'INR', 'Bill payment', '2027-01-10', '2027-01-10T10:00:00+00:00',
                'expense-occurrence-001'
            )
            """
        )

        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                "DELETE FROM expense_schedules WHERE id = 'expense-schedule-001'"
            )

        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                "DELETE FROM expense_occurrences WHERE id = 'expense-occurrence-001'"
            )
    finally:
        connection.close()


def test_migration_6_rollback_leaves_database_at_version_5():
    connection = sqlite3.connect(":memory:")
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")

    try:
        for version in range(1, 6):
            MIGRATIONS[version](connection)

        # Simulate a conflicting pre-existing column so migration_6 fails midway.
        connection.execute(
            "ALTER TABLE transactions ADD COLUMN expense_occurrence_id TEXT"
        )

        with pytest.raises(sqlite3.OperationalError):
            run_migrations(connection)

        connection.rollback()

        assert connection.execute("PRAGMA user_version").fetchone()[0] == 5
        tables = {
            row["name"]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            )
        }
        assert "expense_schedules" not in tables
        assert "expense_occurrences" not in tables
    finally:
        connection.close()
