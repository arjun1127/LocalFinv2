import sqlite3
from datetime import UTC, date, datetime

import pytest

from localfin.core.account import Account, AccountType
from localfin.core.models.transaction import Transaction, TransactionType
from localfin.core.money import Money
from localfin.core.services.balance_service import BalanceService
from localfin.core.services.finance_service import FinanceService
from localfin.db.migrations import run_migrations
from localfin.db.repositories.accounts import AccountRepository
from localfin.db.repositories.errors import RecordNotFoundError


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
