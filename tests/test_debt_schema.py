import sqlite3

import pytest

from localfin.db.migrations import CURRENT_VERSION, MIGRATIONS, run_migrations


def make_database() -> sqlite3.Connection:
    connection = sqlite3.connect(":memory:")
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    run_migrations(connection)
    return connection


def seed_references(connection: sqlite3.Connection) -> None:
    connection.execute(
        """
        INSERT INTO accounts (
            id, name, account_type, currency,
            opening_balance, is_active, created_at
        )
        VALUES ('acc-1', 'Main Bank', 'bank', 'INR', 5000000, 1, '2026-12-01T00:00:00+00:00')
        """
    )
    connection.execute(
        """
        INSERT INTO categories (id, name, category_type, is_system)
        VALUES ('cat-interest', 'Loan Interest', 'expense', 0)
        """
    )
    connection.execute(
        """
        INSERT INTO categories (id, name, category_type, is_system)
        VALUES ('cat-salary', 'Salary', 'income', 0)
        """
    )


def insert_debt(
    connection: sqlite3.Connection,
    *,
    debt_id: str = "debt-1",
    interest_type: str = "variable",
    rate_bps: int = 950,
    currency: str = "INR",
    default_account_id: str | None = "acc-1",
    interest_category_id: str | None = "cat-interest",
) -> None:
    connection.execute(
        """
        INSERT INTO debts (
            id, name, lender, debt_type, original_principal, opening_balance,
            currency, interest_type, annual_interest_rate_bps, start_date,
            default_account_id, interest_category_id, status, notes, created_at
        )
        VALUES (?, 'Home Loan', 'Bank', 'personal_loan', 10000000, 0, ?, ?, ?, '2027-01-01', ?, ?, 'active', '', '2027-01-01T00:00:00+00:00')
        """,
        (
            debt_id,
            currency,
            interest_type,
            rate_bps,
            default_account_id,
            interest_category_id,
        ),
    )


def test_migration_7_creates_debt_tables_and_columns():
    connection = make_database()

    try:
        tables = {
            row["name"]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            )
        }
        assert {"debts", "debt_rate_history", "debt_instalments"}.issubset(tables)

        tx_cols = {
            row["name"] for row in connection.execute("PRAGMA table_info(transactions)")
        }
        assert {"debt_id", "debt_instalment_id"}.issubset(tx_cols)
    finally:
        connection.close()


def test_migration_7_is_idempotent():
    connection = make_database()

    try:
        run_migrations(connection)
        assert (
            connection.execute("PRAGMA user_version").fetchone()[0] == CURRENT_VERSION
        )
        assert CURRENT_VERSION == 7
    finally:
        connection.close()


def test_migration_7_upgrades_populated_v6_database_preserving_data_and_triggers():
    connection = sqlite3.connect(":memory:")
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")

    try:
        for version in range(1, 7):
            MIGRATIONS[version](connection)

        seed_references(connection)
        connection.execute(
            """
            INSERT INTO income_sources (id, name, source_type, description, is_active, created_at)
            VALUES ('src-1', 'Employer', 'employment', '', 1, '2026-12-01T00:00:00+00:00')
            """
        )
        connection.execute(
            """
            INSERT INTO transactions (
                id, account_id, category_id, transaction_type, amount, currency,
                description, transaction_date, created_at, income_source_id
            )
            VALUES (
                'tx-old', 'acc-1', 'cat-salary', 'income', 5000000, 'INR',
                'Existing salary', '2026-12-20', '2026-12-20T10:00:00+00:00', 'src-1'
            )
            """
        )
        connection.execute(
            """
            INSERT INTO transaction_audit (
                id, transaction_id, event_type, reason, snapshot_json, created_at
            )
            VALUES ('aud-1', 'tx-old', 'created', NULL, '{}', '2026-12-20T10:00:00+00:00')
            """
        )

        connection.commit()

        run_migrations(connection)

        assert connection.execute("PRAGMA user_version").fetchone()[0] == 7
        assert connection.execute("PRAGMA foreign_keys").fetchone()[0] == 1
        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []

        row = connection.execute(
            "SELECT id, amount, income_source_id, debt_id FROM transactions WHERE id = 'tx-old'"
        ).fetchone()
        assert row["id"] == "tx-old"
        assert row["amount"] == 5000000
        assert row["income_source_id"] == "src-1"
        assert row["debt_id"] is None

        # Existing immutability triggers survived the table rebuild
        triggers = {
            r["name"]
            for r in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'trigger'"
            )
        }
        assert {
            "validate_transaction_insert",
            "validate_transaction_update",
            "validate_transaction_lineage_insert",
            "validate_transaction_lineage_update",
            "protect_transactions_update",
            "protect_transactions_delete",
            "protect_account_financial_history",
            "protect_category_type",
            "validate_income_transaction_insert",
            "validate_expense_transaction_insert",
            "validate_debt_transaction_insert",
        }.issubset(triggers)

        with pytest.raises(sqlite3.IntegrityError, match="immutable"):
            connection.execute("UPDATE transactions SET amount = 1 WHERE id = 'tx-old'")
        with pytest.raises(sqlite3.IntegrityError, match="deleted"):
            connection.execute("DELETE FROM transactions WHERE id = 'tx-old'")

        # Audit record survived the rebuild and remains linked to tx-old
        audit = connection.execute(
            "SELECT id, transaction_id, event_type FROM transaction_audit WHERE id = 'aud-1'"
        ).fetchone()
        assert audit is not None
        assert audit["transaction_id"] == "tx-old"
        assert audit["event_type"] == "created"

        # No foreign key references the temporary table name
        for table in ("transactions", "transaction_audit", "debts", "debt_instalments"):
            for fk in connection.execute(f"PRAGMA foreign_key_list({table})"):
                assert fk["table"] != "transactions_new"

        # Recreated account/category protection triggers still fire
        with pytest.raises(sqlite3.IntegrityError, match="opening balance"):
            connection.execute(
                "UPDATE accounts SET opening_balance = 1 WHERE id = 'acc-1'"
            )
        with pytest.raises(sqlite3.IntegrityError, match="Category type is locked"):
            connection.execute(
                "UPDATE categories SET category_type = 'expense' WHERE id = 'cat-salary'"
            )

        # Debts table derives balance dynamically instead of storing a mutable column
        debt_cols = {
            row["name"] for row in connection.execute("PRAGMA table_info(debts)")
        }
        assert "outstanding_balance" not in debt_cols
        assert "current_balance" not in debt_cols
        assert "outstanding_principal" not in debt_cols
    finally:
        connection.close()


def test_debt_rate_history_is_append_only_and_validated():
    connection = make_database()

    try:
        seed_references(connection)
        insert_debt(
            connection, debt_id="debt-var", interest_type="variable", rate_bps=950
        )
        insert_debt(connection, debt_id="debt-free", interest_type="none", rate_bps=0)

        # Reject date before debt start_date
        with pytest.raises(sqlite3.IntegrityError, match="Invalid debt interest rate"):
            connection.execute(
                """
                INSERT INTO debt_rate_history (
                    id, debt_id, effective_date, annual_interest_rate_bps, notes, created_at
                )
                VALUES ('r-early', 'debt-var', '2026-12-31', 900, '', '2027-01-01T00:00:00+00:00')
                """
            )

        # Reject non-zero rate for interest-free debt
        with pytest.raises(sqlite3.IntegrityError, match="Invalid debt interest rate"):
            connection.execute(
                """
                INSERT INTO debt_rate_history (
                    id, debt_id, effective_date, annual_interest_rate_bps, notes, created_at
                )
                VALUES ('r-free', 'debt-free', '2027-02-01', 100, '', '2027-02-01T00:00:00+00:00')
                """
            )

        connection.execute(
            """
            INSERT INTO debt_rate_history (
                id, debt_id, effective_date, annual_interest_rate_bps, notes, created_at
            )
            VALUES ('r-1', 'debt-var', '2027-01-01', 950, 'Initial', '2027-01-01T00:00:00+00:00')
            """
        )

        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            connection.execute(
                "UPDATE debt_rate_history SET annual_interest_rate_bps = 1000 WHERE id = 'r-1'"
            )
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            connection.execute("DELETE FROM debt_rate_history WHERE id = 'r-1'")
    finally:
        connection.close()


def test_debt_instalment_snapshot_and_interest_free_checks():
    connection = make_database()

    try:
        seed_references(connection)
        insert_debt(connection, debt_id="debt-free", interest_type="none", rate_bps=0)

        with pytest.raises(sqlite3.IntegrityError, match="does not match"):
            connection.execute(
                """
                INSERT INTO debt_instalments (
                    id, debt_id, due_date, principal_due, interest_due, currency, state, created_at
                )
                VALUES ('i-bad', 'debt-free', '2027-02-01', 100000, 1000, 'INR', 'open', '2027-01-01T00:00:00+00:00')
                """
            )

        connection.execute(
            """
            INSERT INTO debt_instalments (
                id, debt_id, due_date, principal_due, interest_due, currency, state, created_at
            )
            VALUES ('i-1', 'debt-free', '2027-02-01', 100000, 0, 'INR', 'open', '2027-01-01T00:00:00+00:00')
            """
        )

        with pytest.raises(sqlite3.IntegrityError, match="snapshots are immutable"):
            connection.execute(
                "UPDATE debt_instalments SET principal_due = 200000 WHERE id = 'i-1'"
            )

        connection.execute(
            "UPDATE debt_instalments SET state = 'waived' WHERE id = 'i-1'"
        )
        assert (
            connection.execute(
                "SELECT state FROM debt_instalments WHERE id = 'i-1'"
            ).fetchone()["state"]
            == "waived"
        )
    finally:
        connection.close()


def test_debt_transaction_trigger_and_reference_locks():
    connection = make_database()

    try:
        seed_references(connection)
        insert_debt(connection, debt_id="debt-1")

        # Interest expense requires category_id
        with pytest.raises(sqlite3.IntegrityError, match="Invalid debt transaction"):
            connection.execute(
                """
                INSERT INTO transactions (
                    id, account_id, category_id, transaction_type, amount, currency,
                    description, transaction_date, created_at, debt_id
                )
                VALUES (
                    'tx-no-cat', 'acc-1', NULL, 'expense', 100000, 'INR',
                    'Interest', '2027-02-01', '2027-02-01T00:00:00+00:00', 'debt-1'
                )
                """
            )

        # Principal repayment rejects category_id
        with pytest.raises(sqlite3.IntegrityError, match="Invalid debt transaction"):
            connection.execute(
                """
                INSERT INTO transactions (
                    id, account_id, category_id, transaction_type, amount, currency,
                    description, transaction_date, created_at, debt_id
                )
                VALUES (
                    'tx-bad-princ', 'acc-1', 'cat-interest', 'debt_principal_repayment',
                    100000, 'INR', 'Principal', '2027-02-01', '2027-02-01T00:00:00+00:00', 'debt-1'
                )
                """
            )

        # Account currency and interest category type locked by debt
        with pytest.raises(sqlite3.IntegrityError, match="locked by debts"):
            connection.execute(
                "UPDATE accounts SET currency = 'JPY' WHERE id = 'acc-1'"
            )
        with pytest.raises(sqlite3.IntegrityError, match="locked by debts"):
            connection.execute(
                "UPDATE categories SET category_type = 'income' WHERE id = 'cat-interest'"
            )

        # Valid loan proceeds insert
        connection.execute(
            """
            INSERT INTO transactions (
                id, account_id, category_id, transaction_type, amount, currency,
                description, transaction_date, created_at, debt_id
            )
            VALUES (
                'tx-loan', 'acc-1', NULL, 'loan_proceeds', 10000000, 'INR',
                'Disbursed', '2027-01-01', '2027-01-01T00:00:00+00:00', 'debt-1'
            )
            """
        )

        # ON DELETE RESTRICT prevents deleting referenced debt
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute("DELETE FROM debts WHERE id = 'debt-1'")
    finally:
        connection.close()


def test_migration_7_rollback_preserves_v6_and_foreign_keys():
    connection = sqlite3.connect(":memory:")
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")

    try:
        for version in range(1, 7):
            MIGRATIONS[version](connection)

        # Simulate conflict so migration_7 fails midway
        connection.execute("CREATE TABLE debts (id TEXT PRIMARY KEY)")

        with pytest.raises(sqlite3.OperationalError):
            run_migrations(connection)

        assert connection.execute("PRAGMA user_version").fetchone()[0] == 6
        assert connection.execute("PRAGMA foreign_keys").fetchone()[0] == 1
    finally:
        connection.close()
