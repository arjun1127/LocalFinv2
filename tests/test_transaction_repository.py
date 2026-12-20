import json
import sqlite3
from dataclasses import replace
from datetime import date

import pytest

from localfin.core.models.account import Account, AccountType
from localfin.core.models.category import Category, CategoryType
from localfin.core.models.transaction import Transaction, TransactionType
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
    categories = CategoryRepository(connection)
    transactions = TransactionRepository(connection)

    main_account = Account(
        name="Main Bank",
        account_type=AccountType.BANK,
        currency="INR",
        opening_balance=100000,
    )

    savings_account = Account(
        name="Savings",
        account_type=AccountType.BANK,
        currency="INR",
    )

    yen_account = Account(
        name="Japan Account",
        account_type=AccountType.BANK,
        currency="JPY",
    )

    for account in (main_account, savings_account, yen_account):
        accounts.create(account)

    salary = Category("Salary", CategoryType.INCOME)
    food = Category("Food", CategoryType.EXPENSE)

    categories.create(salary)
    categories.create(food)

    yield {
        "connection": connection,
        "accounts": accounts,
        "categories": categories,
        "transactions": transactions,
        "main": main_account,
        "savings": savings_account,
        "yen": yen_account,
        "salary": salary,
        "food": food,
    }

    connection.close()


def make_expense(finance_db, **overrides):
    values = {
        "account_id": finance_db["main"].id,
        "category_id": finance_db["food"].id,
        "transaction_type": TransactionType.EXPENSE,
        "amount": 15000,
        "currency": "INR",
        "description": "Groceries",
        "transaction_date": date(2026, 12, 17),
    }
    values.update(overrides)

    return Transaction(**values)


def test_transaction_create_and_retrieve(finance_db):
    repository = finance_db["transactions"]
    transaction = make_expense(finance_db)

    repository.create(transaction)

    retrieved = repository.get_by_id(transaction.id)

    assert retrieved == transaction


def test_missing_source_account_rejected(finance_db):
    transaction = make_expense(
        finance_db,
        account_id="missing-account",
    )

    with pytest.raises(RecordNotFoundError):
        finance_db["transactions"].create(transaction)


def test_transaction_currency_must_match_account(finance_db):
    transaction = make_expense(
        finance_db,
        currency="JPY",
    )

    with pytest.raises(ValueError, match="currency"):
        finance_db["transactions"].create(transaction)


def test_missing_category_rejected(finance_db):
    transaction = make_expense(
        finance_db,
        category_id="missing-category",
    )

    with pytest.raises(RecordNotFoundError):
        finance_db["transactions"].create(transaction)


def test_category_type_must_match_transaction(finance_db):
    transaction = make_expense(
        finance_db,
        category_id=finance_db["salary"].id,
    )

    with pytest.raises(ValueError, match="category"):
        finance_db["transactions"].create(transaction)


def test_create_transfer(finance_db):
    transaction = Transaction(
        account_id=finance_db["main"].id,
        destination_account_id=finance_db["savings"].id,
        transaction_type=TransactionType.TRANSFER,
        amount=25000,
        currency="INR",
        transaction_date=date(2026, 12, 17),
    )

    repository = finance_db["transactions"]
    repository.create(transaction)

    retrieved = repository.get_by_id(transaction.id)

    assert retrieved is not None
    assert retrieved == transaction
    assert retrieved.destination_account_id == finance_db["savings"].id


def test_missing_destination_account_rejected(finance_db):
    transaction = Transaction(
        account_id=finance_db["main"].id,
        destination_account_id="missing-account",
        transaction_type=TransactionType.TRANSFER,
        amount=25000,
        currency="INR",
        transaction_date=date(2026, 12, 17),
    )

    with pytest.raises(RecordNotFoundError):
        finance_db["transactions"].create(transaction)


def test_cross_currency_transfer_rejected(finance_db):
    transaction = Transaction(
        account_id=finance_db["main"].id,
        destination_account_id=finance_db["yen"].id,
        transaction_type=TransactionType.TRANSFER,
        amount=25000,
        currency="INR",
        transaction_date=date(2026, 12, 17),
    )

    with pytest.raises(ValueError, match="Cross-currency"):
        finance_db["transactions"].create(transaction)


def test_list_filter_by_transaction_type(finance_db):
    repository = finance_db["transactions"]

    expense = make_expense(finance_db)
    income = make_expense(
        finance_db,
        transaction_type=TransactionType.INCOME,
        category_id=finance_db["salary"].id,
    )

    repository.create(expense)
    repository.create(income)

    results = repository.list_all(transaction_type=TransactionType.INCOME)

    assert len(results) == 1
    assert results[0].id == income.id


def test_list_filter_by_date_range(finance_db):
    repository = finance_db["transactions"]

    older = make_expense(
        finance_db,
        transaction_date=date(2026, 12, 10),
    )
    newer = make_expense(
        finance_db,
        transaction_date=date(2026, 12, 17),
    )

    repository.create(older)
    repository.create(newer)

    results = repository.list_all(
        start_date=date(2026, 12, 15),
        end_date=date(2026, 12, 20),
    )

    assert len(results) == 1
    assert results[0].id == newer.id


def test_account_filter_includes_both_sides_of_transfer(finance_db):
    repository = finance_db["transactions"]

    outgoing = Transaction(
        account_id=finance_db["main"].id,
        destination_account_id=finance_db["savings"].id,
        transaction_type=TransactionType.TRANSFER,
        amount=10000,
        currency="INR",
        transaction_date=date(2026, 12, 17),
    )

    incoming = Transaction(
        account_id=finance_db["savings"].id,
        destination_account_id=finance_db["main"].id,
        transaction_type=TransactionType.TRANSFER,
        amount=5000,
        currency="INR",
        transaction_date=date(2026, 12, 16),
    )

    repository.create(outgoing)
    repository.create(incoming)

    results = repository.list_all(account_id=finance_db["main"].id)

    assert {item.id for item in results} == {
        outgoing.id,
        incoming.id,
    }


def test_list_filter_by_category(finance_db):
    repository = finance_db["transactions"]
    transaction = make_expense(finance_db)

    repository.create(transaction)

    results = repository.list_all(category_id=finance_db["food"].id)

    assert len(results) == 1
    assert results[0].id == transaction.id


def test_list_pagination(finance_db):
    repository = finance_db["transactions"]

    for day in range(1, 4):
        repository.create(
            make_expense(
                finance_db,
                transaction_date=date(2026, 12, day),
            )
        )

    first_page = repository.list_all(limit=2)
    second_page = repository.list_all(limit=2, offset=2)

    assert len(first_page) == 2
    assert len(second_page) == 1


def test_invalid_date_range_rejected(finance_db):
    with pytest.raises(ValueError, match="start_date"):
        finance_db["transactions"].list_all(
            start_date=date(2026, 12, 20),
            end_date=date(2026, 12, 10),
        )


def test_invalid_limit_rejected(finance_db):
    with pytest.raises(ValueError):
        finance_db["transactions"].list_all(limit=0)


def test_posted_transaction_update_is_rejected(finance_db):
    repository = finance_db["transactions"]
    original = make_expense(finance_db)
    repository.create(original)

    updated = replace(
        original,
        amount=20000,
        description="Updated groceries",
    )

    with pytest.raises(ValueError, match="immutable"):
        repository.update(updated)

    retrieved = repository.get_by_id(original.id)
    assert retrieved == original


def test_update_missing_transaction_rejected(finance_db):
    transaction = make_expense(finance_db)

    with pytest.raises(ValueError, match="immutable"):
        finance_db["transactions"].update(transaction)


def test_transaction_creation_generates_audit_event(finance_db):
    repository = finance_db["transactions"]
    transaction = make_expense(finance_db)

    repository.create(transaction)

    history = repository.get_audit_history(transaction.id)

    assert len(history) == 1
    assert history[0]["event_type"] == "created"
    assert history[0]["reason"] is None

    snapshot = json.loads(history[0]["snapshot_json"])
    assert snapshot["id"] == transaction.id
    assert snapshot["amount"] == transaction.amount
    assert snapshot["currency"] == transaction.currency


def test_reversal_requires_a_reason(finance_db):
    repository = finance_db["transactions"]
    original = make_expense(finance_db)
    repository.create(original)

    reversal = Transaction(
        account_id=original.account_id,
        category_id=original.category_id,
        transaction_type=original.transaction_type,
        amount=original.amount,
        currency=original.currency,
        transaction_date=date(2026, 12, 18),
        reversal_of_id=original.id,
    )

    with pytest.raises(ValueError, match="audit reason"):
        repository.create(reversal)


def test_reversal_creates_linked_record_and_audit_events(finance_db):
    repository = finance_db["transactions"]
    original = make_expense(finance_db)
    repository.create(original)

    reversal = Transaction(
        account_id=original.account_id,
        category_id=original.category_id,
        transaction_type=original.transaction_type,
        amount=original.amount,
        currency=original.currency,
        transaction_date=date(2026, 12, 18),
        reversal_of_id=original.id,
    )

    repository.create(reversal, audit_reason="Duplicate charge")

    assert repository.get_reversal_for(original.id) == reversal

    original_history = repository.get_audit_history(original.id)
    assert [row["event_type"] for row in original_history] == ["created", "reversed"]
    assert original_history[1]["related_transaction_id"] == reversal.id
    assert original_history[1]["reason"] == "Duplicate charge"


def test_cannot_correct_already_reversed_transaction(finance_db):
    repository = finance_db["transactions"]
    original = make_expense(finance_db)
    repository.create(original)

    reversal = Transaction(
        account_id=original.account_id,
        category_id=original.category_id,
        transaction_type=original.transaction_type,
        amount=original.amount,
        currency=original.currency,
        transaction_date=date(2026, 12, 18),
        reversal_of_id=original.id,
    )
    repository.create(reversal, audit_reason="Void transaction")

    correction = Transaction(
        account_id=original.account_id,
        category_id=original.category_id,
        transaction_type=original.transaction_type,
        amount=12000,
        currency=original.currency,
        transaction_date=date(2026, 12, 18),
        corrects_transaction_id=original.id,
    )

    with pytest.raises(ValueError, match="reversed transaction cannot be corrected"):
        repository.create(correction, audit_reason="Replace amount")
