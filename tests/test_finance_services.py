import sqlite3
from datetime import UTC, date, datetime

import pytest

from localfin.core.models.account import Account, AccountType
from localfin.core.models.category import Category, CategoryType
from localfin.core.models.transaction import Transaction, TransactionType
from localfin.core.money import Money
from localfin.core.services.balance_service import BalanceService
from localfin.core.services.finance_service import FinanceService
from localfin.db.migrations import run_migrations
from localfin.db.repositories.accounts import AccountRepository
from localfin.db.repositories.categories import CategoryRepository
from localfin.db.repositories.errors import RecordNotFoundError
from localfin.db.repositories.transactions import TransactionRepository


@pytest.fixture
def finance_db():
    connection = sqlite3.connect(":memory:")
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")

    run_migrations(connection)

    accounts = AccountRepository(connection)

    main = Account(
        name="Main Bank",
        account_type=AccountType.BANK,
        currency="INR",
        opening_balance=100000,
    )

    savings = Account(
        name="Savings",
        account_type=AccountType.BANK,
        currency="INR",
        opening_balance=25000,
    )

    yen = Account(
        name="Japan Account",
        account_type=AccountType.BANK,
        currency="JPY",
        opening_balance=5000,
    )

    inactive = Account(
        name="Old Account",
        account_type=AccountType.BANK,
        currency="INR",
        opening_balance=50000,
        is_active=False,
    )

    for account in (main, savings, yen, inactive):
        accounts.create(account)

    connection.commit()

    yield {
        "connection": connection,
        "accounts": accounts,
        "main": main,
        "savings": savings,
        "yen": yen,
        "inactive": inactive,
        "finance": FinanceService(connection),
        "balances": BalanceService(connection),
    }

    connection.close()


def add_transaction(
    finance_db,
    *,
    account_id,
    transaction_type,
    amount,
    transaction_date,
    destination_account_id=None,
):
    transaction = Transaction(
        account_id=account_id,
        destination_account_id=destination_account_id,
        transaction_type=transaction_type,
        amount=amount,
        currency="INR",
        transaction_date=transaction_date,
    )

    finance_db["finance"].record_transaction(transaction)
    return transaction


# Balance calculations


def test_opening_balance(finance_db):
    result = finance_db["balances"].get_balance(finance_db["main"].id)

    assert result.balance == Money.from_major("1000.00", "INR")


def test_expense_reduces_balance(finance_db):
    add_transaction(
        finance_db,
        account_id=finance_db["main"].id,
        transaction_type=TransactionType.EXPENSE,
        amount=15000,
        transaction_date=date(2026, 12, 10),
    )

    result = finance_db["balances"].get_balance(finance_db["main"].id)

    assert result.balance == Money.from_major("850.00", "INR")


def test_income_increases_balance(finance_db):
    add_transaction(
        finance_db,
        account_id=finance_db["main"].id,
        transaction_type=TransactionType.INCOME,
        amount=50000,
        transaction_date=date(2026, 12, 10),
    )

    result = finance_db["balances"].get_balance(finance_db["main"].id)

    assert result.balance == Money.from_major("1500.00", "INR")


def test_transfer_updates_both_account_balances(finance_db):
    finance_db["finance"].transfer_funds(
        source_account_id=finance_db["main"].id,
        destination_account_id=finance_db["savings"].id,
        amount=Money.from_major("250.00", "INR"),
        transaction_date=date(2026, 12, 10),
        description="Savings transfer",
    )

    main_balance = finance_db["balances"].get_balance(finance_db["main"].id)

    savings_balance = finance_db["balances"].get_balance(finance_db["savings"].id)

    assert main_balance.balance == Money.from_major("750.00", "INR")
    assert savings_balance.balance == Money.from_major("500.00", "INR")


def test_historical_balance(finance_db):
    add_transaction(
        finance_db,
        account_id=finance_db["main"].id,
        transaction_type=TransactionType.EXPENSE,
        amount=10000,
        transaction_date=date(2026, 12, 10),
    )

    add_transaction(
        finance_db,
        account_id=finance_db["main"].id,
        transaction_type=TransactionType.EXPENSE,
        amount=20000,
        transaction_date=date(2026, 12, 15),
    )

    result = finance_db["balances"].get_balance(
        finance_db["main"].id,
        as_of=date(2026, 12, 12),
    )

    assert result.balance == Money.from_major("900.00", "INR")
    assert result.as_of == date(2026, 12, 12)


def test_list_all_account_balances(finance_db):
    results = finance_db["balances"].list_balances()

    assert len(results) == 4
    assert all(isinstance(item.balance, Money) for item in results)


def test_inactive_accounts_can_be_excluded(finance_db):
    results = finance_db["balances"].list_balances(include_inactive=False)

    assert len(results) == 3

    account_ids = {item.account_id for item in results}

    assert finance_db["inactive"].id not in account_ids


def test_missing_account_balance_raises(finance_db):
    with pytest.raises(RecordNotFoundError):
        finance_db["balances"].get_balance("missing-account")


def test_datetime_rejected_as_historical_date(finance_db):
    with pytest.raises(TypeError):
        finance_db["balances"].get_balance(
            finance_db["main"].id,
            as_of=datetime(2026, 12, 10, tzinfo=UTC),
        )


# Financial service and transfer validation


def test_transfer_funds_creates_transaction(finance_db):
    transaction = finance_db["finance"].transfer_funds(
        source_account_id=finance_db["main"].id,
        destination_account_id=finance_db["savings"].id,
        amount=Money.from_major("100.00", "INR"),
        transaction_date=date(2026, 12, 10),
        description="Monthly savings",
    )

    assert transaction.transaction_type == TransactionType.TRANSFER
    assert transaction.amount == 10000
    assert transaction.destination_account_id == finance_db["savings"].id


def test_cross_currency_transfer_rejected(finance_db):
    with pytest.raises(ValueError, match="Cross-currency"):
        finance_db["finance"].transfer_funds(
            source_account_id=finance_db["main"].id,
            destination_account_id=finance_db["yen"].id,
            amount=Money.from_major("100.00", "INR"),
            transaction_date=date(2026, 12, 10),
        )


def test_zero_transfer_rejected(finance_db):
    with pytest.raises(ValueError, match="greater than zero"):
        finance_db["finance"].transfer_funds(
            source_account_id=finance_db["main"].id,
            destination_account_id=finance_db["savings"].id,
            amount=Money.from_major("0", "INR"),
            transaction_date=date(2026, 12, 10),
        )


def test_same_account_transfer_rejected(finance_db):
    with pytest.raises(ValueError, match="different"):
        finance_db["finance"].transfer_funds(
            source_account_id=finance_db["main"].id,
            destination_account_id=finance_db["main"].id,
            amount=Money.from_major("100.00", "INR"),
            transaction_date=date(2026, 12, 10),
        )


def test_transfer_to_inactive_account_rejected(finance_db):
    with pytest.raises(ValueError, match="active"):
        finance_db["finance"].transfer_funds(
            source_account_id=finance_db["main"].id,
            destination_account_id=finance_db["inactive"].id,
            amount=Money.from_major("100.00", "INR"),
            transaction_date=date(2026, 12, 10),
        )


def test_transfer_rolls_back_with_database_transaction(finance_db):
    connection = finance_db["connection"]
    service = finance_db["finance"]

    with pytest.raises(RuntimeError, match="Simulated failure"), connection:
        service.transfer_funds(
            source_account_id=finance_db["main"].id,
            destination_account_id=finance_db["savings"].id,
            amount=Money.from_major("100.00", "INR"),
            transaction_date=date(2026, 12, 10),
        )

        raise RuntimeError("Simulated failure")

    count = connection.execute(
        """
        SELECT COUNT(*)
        FROM transactions
        WHERE transaction_type = 'transfer'
        """
    ).fetchone()[0]

    assert count == 0


def test_reversal_inverts_balance_effect(finance_db):
    original = add_transaction(
        finance_db,
        account_id=finance_db["main"].id,
        transaction_type=TransactionType.EXPENSE,
        amount=20000,
        transaction_date=date(2026, 12, 10),
    )

    assert finance_db["balances"].get_balance(
        finance_db["main"].id
    ).balance == Money.from_major("800.00", "INR")

    reversal = Transaction(
        account_id=original.account_id,
        category_id=original.category_id,
        transaction_type=original.transaction_type,
        amount=original.amount,
        currency=original.currency,
        transaction_date=date(2026, 12, 11),
        reversal_of_id=original.id,
    )
    TransactionRepository(finance_db["connection"]).create(
        reversal,
        audit_reason="Wrong amount",
    )

    assert finance_db["balances"].get_balance(
        finance_db["main"].id
    ).balance == Money.from_major("1000.00", "INR")


def test_reverse_expense_restores_balance(finance_db):
    finance = finance_db["finance"]
    original = add_transaction(
        finance_db,
        account_id=finance_db["main"].id,
        transaction_type=TransactionType.EXPENSE,
        amount=20000,
        transaction_date=date(2026, 12, 10),
    )

    reversal = finance.reverse_transaction(
        original.id,
        reason="Duplicate charge",
        reversal_date=date(2026, 12, 12),
    )

    assert reversal.reversal_of_id == original.id
    assert reversal.amount == original.amount
    assert reversal.transaction_type == TransactionType.EXPENSE
    assert finance._transactions.get_by_id(original.id) == original
    assert finance_db["balances"].get_balance(
        finance_db["main"].id
    ).balance == Money.from_major("1000.00", "INR")


def test_reverse_transfer_restores_both_balances(finance_db):
    finance = finance_db["finance"]
    transfer = finance.transfer_funds(
        source_account_id=finance_db["main"].id,
        destination_account_id=finance_db["savings"].id,
        amount=Money.from_major("250.00", "INR"),
        transaction_date=date(2026, 12, 10),
    )

    finance.reverse_transaction(
        transfer.id,
        reason="Sent to wrong account",
        reversal_date=date(2026, 12, 11),
    )

    assert finance_db["balances"].get_balance(
        finance_db["main"].id
    ).balance == Money.from_major("1000.00", "INR")
    assert finance_db["balances"].get_balance(
        finance_db["savings"].id
    ).balance == Money.from_major("250.00", "INR")


def test_reverse_rejects_missing_and_repeat_reversals(finance_db):
    finance = finance_db["finance"]

    with pytest.raises(RecordNotFoundError):
        finance.reverse_transaction(
            "missing-tx",
            reason="Missing",
            reversal_date=date(2026, 12, 11),
        )

    original = add_transaction(
        finance_db,
        account_id=finance_db["main"].id,
        transaction_type=TransactionType.EXPENSE,
        amount=10000,
        transaction_date=date(2026, 12, 10),
    )
    reversal = finance.reverse_transaction(
        original.id,
        reason="Reversed once",
        reversal_date=date(2026, 12, 11),
    )

    with pytest.raises(ValueError, match="already been reversed"):
        finance.reverse_transaction(
            original.id,
            reason="Reverse again",
            reversal_date=date(2026, 12, 12),
        )

    with pytest.raises(ValueError, match="cannot be reversed"):
        finance.reverse_transaction(
            reversal.id,
            reason="Reverse the reversal",
            reversal_date=date(2026, 12, 12),
        )


def test_correct_transaction_creates_reversal_and_replacement(finance_db):
    finance = finance_db["finance"]
    repository = finance._transactions
    original = add_transaction(
        finance_db,
        account_id=finance_db["main"].id,
        transaction_type=TransactionType.EXPENSE,
        amount=20000,
        transaction_date=date(2026, 12, 10),
    )
    replacement = Transaction(
        account_id=finance_db["main"].id,
        transaction_type=TransactionType.EXPENSE,
        amount=15000,
        currency="INR",
        transaction_date=date(2026, 12, 10),
        description="Corrected groceries",
    )

    reversal, persisted_replacement = finance.correct_transaction(
        original.id,
        replacement,
        reason="Typo in receipt amount",
        correction_date=date(2026, 12, 12),
    )

    assert reversal.reversal_of_id == original.id
    assert persisted_replacement.corrects_transaction_id == original.id
    assert repository.get_by_id(original.id) == original
    assert repository.get_reversal_for(original.id) == reversal
    assert repository.get_correction_for(original.id) == persisted_replacement
    assert finance_db["balances"].get_balance(
        finance_db["main"].id
    ).balance == Money.from_major("850.00", "INR")


def test_correction_rolls_back_if_reversal_fails(
    finance_db,
    monkeypatch,
):
    finance = finance_db["finance"]
    repository = finance._transactions

    original = add_transaction(
        finance_db,
        account_id=finance_db["main"].id,
        transaction_type=TransactionType.EXPENSE,
        amount=15000,
        transaction_date=date(2026, 12, 10),
    )

    replacement = Transaction(
        account_id=finance_db["main"].id,
        transaction_type=TransactionType.EXPENSE,
        amount=10000,
        currency="INR",
        transaction_date=date(2026, 12, 10),
        description="Replacement",
    )

    original_create = repository.create

    def fail_on_reversal(transaction, *, audit_reason=None):
        if transaction.reversal_of_id is not None:
            raise RuntimeError("Simulated reversal failure")
        return original_create(
            transaction,
            audit_reason=audit_reason,
        )

    monkeypatch.setattr(repository, "create", fail_on_reversal)

    with pytest.raises(RuntimeError, match="Simulated reversal failure"):
        finance.correct_transaction(
            original.id,
            replacement,
            reason="Correction rollback test",
            correction_date=date(2026, 12, 18),
        )

    assert repository.get_reversal_for(original.id) is None
    assert repository.get_correction_for(original.id) is None

    balance = finance_db["balances"].get_balance(finance_db["main"].id)
    assert balance.balance == Money.from_major("850.00", "INR")


def test_historical_balance_reflects_reversal_date(finance_db):
    finance = finance_db["finance"]
    original = add_transaction(
        finance_db,
        account_id=finance_db["main"].id,
        transaction_type=TransactionType.EXPENSE,
        amount=20000,
        transaction_date=date(2026, 12, 10),
    )
    finance.reverse_transaction(
        original.id,
        reason="Reversed later",
        reversal_date=date(2026, 12, 15),
    )

    before_reversal = finance_db["balances"].get_balance(
        finance_db["main"].id,
        as_of=date(2026, 12, 12),
    )
    after_reversal = finance_db["balances"].get_balance(
        finance_db["main"].id,
        as_of=date(2026, 12, 15),
    )

    assert before_reversal.balance == Money.from_major("800.00", "INR")
    assert after_reversal.balance == Money.from_major("1000.00", "INR")


def _seed_income_records(finance_db):
    connection = finance_db["connection"]
    category = Category("Salary", CategoryType.INCOME)
    CategoryRepository(connection).create(category)

    for source_id, schedule_id, occurrence_id in (
        ("source-001", "schedule-001", "occurrence-001"),
        ("source-002", "schedule-002", "occurrence-002"),
    ):
        connection.execute(
            """
            INSERT INTO income_sources (
                id, name, source_type, description, is_active, created_at
            )
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                source_id,
                f"Employer {source_id}",
                "employment",
                "",
                1,
                "2026-12-01T10:00:00+00:00",
            ),
        )
        connection.execute(
            """
            INSERT INTO income_schedules (
                id, income_source_id, name, frequency, interval_count,
                expected_amount, currency, category_id, receiving_account_id,
                start_date, end_date, is_active, created_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                schedule_id,
                source_id,
                "Monthly Salary",
                "monthly",
                1,
                500000,
                "INR",
                category.id,
                finance_db["main"].id,
                "2026-12-01",
                None,
                1,
                "2026-12-01T10:00:00+00:00",
            ),
        )
        connection.execute(
            """
            INSERT INTO income_occurrences (
                id, schedule_id, due_date, expected_amount, currency, state, created_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                occurrence_id,
                schedule_id,
                "2026-12-31",
                500000,
                "INR",
                "open",
                "2026-12-01T10:00:00+00:00",
            ),
        )

    return category


def test_reverse_income_preserves_income_linkage(finance_db):
    finance = finance_db["finance"]
    category = _seed_income_records(finance_db)

    original = Transaction(
        account_id=finance_db["main"].id,
        category_id=category.id,
        transaction_type=TransactionType.INCOME,
        amount=500000,
        currency="INR",
        transaction_date=date(2026, 12, 10),
        income_source_id="source-001",
        income_occurrence_id="occurrence-001",
    )
    finance.record_transaction(original)

    reversal = finance.reverse_transaction(
        original.id,
        reason="Recorded twice",
        reversal_date=date(2026, 12, 11),
    )

    assert reversal.income_source_id == "source-001"
    assert reversal.income_occurrence_id == "occurrence-001"
    assert finance_db["balances"].get_balance(
        finance_db["main"].id
    ).balance == Money.from_major("1000.00", "INR")


def test_correct_income_preserves_income_linkage_by_default(finance_db):
    finance = finance_db["finance"]
    category = _seed_income_records(finance_db)

    original = Transaction(
        account_id=finance_db["main"].id,
        category_id=category.id,
        transaction_type=TransactionType.INCOME,
        amount=500000,
        currency="INR",
        transaction_date=date(2026, 12, 10),
        income_source_id="source-001",
        income_occurrence_id="occurrence-001",
    )
    finance.record_transaction(original)

    replacement = Transaction(
        account_id=finance_db["main"].id,
        category_id=category.id,
        transaction_type=TransactionType.INCOME,
        amount=450000,
        currency="INR",
        transaction_date=date(2026, 12, 10),
    )

    reversal, corrected = finance.correct_transaction(
        original.id,
        replacement,
        reason="Net salary after TDS",
        correction_date=date(2026, 12, 12),
    )

    assert reversal.income_source_id == "source-001"
    assert reversal.income_occurrence_id == "occurrence-001"
    assert corrected.income_source_id == "source-001"
    assert corrected.income_occurrence_id == "occurrence-001"
    assert finance_db["balances"].get_balance(
        finance_db["main"].id
    ).balance == Money.from_major("5500.00", "INR")


def test_correct_income_keeps_explicit_replacement_income_reference(finance_db):
    finance = finance_db["finance"]
    category = _seed_income_records(finance_db)

    original = Transaction(
        account_id=finance_db["main"].id,
        category_id=category.id,
        transaction_type=TransactionType.INCOME,
        amount=500000,
        currency="INR",
        transaction_date=date(2026, 12, 10),
        income_source_id="source-001",
        income_occurrence_id="occurrence-001",
    )
    finance.record_transaction(original)

    replacement = Transaction(
        account_id=finance_db["main"].id,
        category_id=category.id,
        transaction_type=TransactionType.INCOME,
        amount=500000,
        currency="INR",
        transaction_date=date(2026, 12, 10),
        income_source_id="source-002",
        income_occurrence_id="occurrence-002",
    )

    reversal, corrected = finance.correct_transaction(
        original.id,
        replacement,
        reason="Assigned to wrong employer",
        correction_date=date(2026, 12, 12),
    )

    assert reversal.income_source_id == "source-001"
    assert reversal.income_occurrence_id == "occurrence-001"
    assert corrected.income_source_id == "source-002"
    assert corrected.income_occurrence_id == "occurrence-002"
