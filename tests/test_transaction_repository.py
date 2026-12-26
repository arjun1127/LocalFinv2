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


def _seed_income_occurrence(
    finance_db,
    *,
    source_id: str = "source-001",
    schedule_id: str = "schedule-001",
    occurrence_id: str = "occurrence-001",
    category_id: str | None = None,
    account_id: str | None = None,
    currency: str = "INR",
    expected_amount: int = 500000,
) -> tuple[str, str]:
    connection = finance_db["connection"]
    cat_id = category_id or finance_db["salary"].id
    acc_id = account_id or finance_db["main"].id

    connection.execute(
        """
        INSERT INTO income_sources (
            id, name, source_type, description, is_active, created_at
        )
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        (
            source_id,
            f"Source {source_id}",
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
            expected_amount,
            currency,
            cat_id,
            acc_id,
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
            expected_amount,
            currency,
            "open",
            "2026-12-01T10:00:00+00:00",
        ),
    )
    return source_id, occurrence_id


def test_transaction_can_be_linked_to_income_source(finance_db):
    source_id, _ = _seed_income_occurrence(finance_db)

    transaction = Transaction(
        account_id=finance_db["main"].id,
        category_id=finance_db["salary"].id,
        transaction_type=TransactionType.INCOME,
        amount=5000000,
        currency="INR",
        transaction_date=date(2026, 12, 31),
        income_source_id=source_id,
    )

    repository = finance_db["transactions"]
    repository.create(transaction)

    retrieved = repository.get_by_id(transaction.id)

    assert retrieved is not None
    assert retrieved.income_source_id == source_id
    assert retrieved.income_occurrence_id is None


def test_income_transaction_persists_linkage_and_audit_snapshot(finance_db):
    repository = finance_db["transactions"]
    source_id, occurrence_id = _seed_income_occurrence(finance_db)

    transaction = make_expense(
        finance_db,
        transaction_type=TransactionType.INCOME,
        category_id=finance_db["salary"].id,
        amount=500000,
        description="December salary",
        income_source_id=source_id,
        income_occurrence_id=occurrence_id,
    )
    repository.create(transaction)

    retrieved = repository.get_by_id(transaction.id)
    assert retrieved == transaction
    assert retrieved is not None
    assert retrieved.income_source_id == source_id
    assert retrieved.income_occurrence_id == occurrence_id

    history = repository.get_audit_history(transaction.id)
    snapshot = json.loads(history[0]["snapshot_json"])
    assert snapshot["income_source_id"] == source_id
    assert snapshot["income_occurrence_id"] == occurrence_id


def test_missing_income_source_or_occurrence_rejected(finance_db):
    repository = finance_db["transactions"]

    missing_source = make_expense(
        finance_db,
        transaction_type=TransactionType.INCOME,
        category_id=finance_db["salary"].id,
        income_source_id="missing-source",
    )
    with pytest.raises(RecordNotFoundError, match="Income source not found"):
        repository.create(missing_source)

    source_id, _ = _seed_income_occurrence(finance_db)
    missing_occurrence = make_expense(
        finance_db,
        transaction_type=TransactionType.INCOME,
        category_id=finance_db["salary"].id,
        income_source_id=source_id,
        income_occurrence_id="missing-occurrence",
    )
    with pytest.raises(RecordNotFoundError, match="Income occurrence not found"):
        repository.create(missing_occurrence)


def test_income_occurrence_mismatch_rejected(finance_db):
    repository = finance_db["transactions"]
    source_id, occurrence_id = _seed_income_occurrence(finance_db)
    other_source_id, _ = _seed_income_occurrence(
        finance_db,
        source_id="source-002",
        schedule_id="schedule-002",
        occurrence_id="occurrence-002",
    )

    extra_category = Category("Bonus", CategoryType.INCOME)
    finance_db["categories"].create(extra_category)

    wrong_source = make_expense(
        finance_db,
        transaction_type=TransactionType.INCOME,
        category_id=finance_db["salary"].id,
        income_source_id=other_source_id,
        income_occurrence_id=occurrence_id,
    )
    with pytest.raises(ValueError, match="does not belong"):
        repository.create(wrong_source)

    wrong_currency = make_expense(
        finance_db,
        account_id=finance_db["yen"].id,
        currency="JPY",
        transaction_type=TransactionType.INCOME,
        category_id=finance_db["salary"].id,
        income_source_id=source_id,
        income_occurrence_id=occurrence_id,
    )
    with pytest.raises(ValueError, match="currency"):
        repository.create(wrong_currency)

    wrong_category = make_expense(
        finance_db,
        transaction_type=TransactionType.INCOME,
        category_id=extra_category.id,
        income_source_id=source_id,
        income_occurrence_id=occurrence_id,
    )
    with pytest.raises(ValueError, match="category"):
        repository.create(wrong_category)


def test_reversal_must_match_income_references(finance_db):
    repository = finance_db["transactions"]
    source_id, occurrence_id = _seed_income_occurrence(finance_db)

    original = make_expense(
        finance_db,
        transaction_type=TransactionType.INCOME,
        category_id=finance_db["salary"].id,
        amount=500000,
        income_source_id=source_id,
        income_occurrence_id=occurrence_id,
    )
    repository.create(original)

    bad_reversal = Transaction(
        account_id=original.account_id,
        category_id=original.category_id,
        transaction_type=original.transaction_type,
        amount=original.amount,
        currency=original.currency,
        transaction_date=date(2026, 12, 18),
        reversal_of_id=original.id,
        income_source_id=source_id,
        income_occurrence_id=None,
    )

    with pytest.raises(ValueError, match="financial details"):
        repository.create(bad_reversal, audit_reason="Missing occurrence link")
