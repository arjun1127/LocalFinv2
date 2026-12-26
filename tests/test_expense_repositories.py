import sqlite3
from dataclasses import replace
from datetime import date

import pytest

from localfin.core.models.account import Account, AccountType
from localfin.core.models.category import Category, CategoryType
from localfin.core.models.expense import (
    ExpenseFrequency,
    ExpenseOccurrenceState,
    ExpenseSchedule,
)
from localfin.core.models.transaction import Transaction, TransactionType
from localfin.db.migrations import run_migrations
from localfin.db.repositories.accounts import AccountRepository
from localfin.db.repositories.categories import CategoryRepository
from localfin.db.repositories.errors import RecordNotFoundError
from localfin.db.repositories.expense import (
    ExpenseOccurrenceRepository,
    ExpenseScheduleRepository,
)
from localfin.db.repositories.transactions import TransactionRepository


@pytest.fixture
def expense_db():
    connection = sqlite3.connect(":memory:")
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")

    run_migrations(connection)

    account = Account("Main Bank", AccountType.BANK, opening_balance=5000000)
    category = Category("Electricity", CategoryType.EXPENSE)

    AccountRepository(connection).create(account)
    CategoryRepository(connection).create(category)

    yield {
        "connection": connection,
        "account": account,
        "category": category,
        "schedules": ExpenseScheduleRepository(connection),
        "occurrences": ExpenseOccurrenceRepository(connection),
        "transactions": TransactionRepository(connection),
    }

    connection.close()


def make_schedule(expense_db, **overrides):
    values = {
        "name": "Electricity Bill",
        "frequency": ExpenseFrequency.MONTHLY,
        "expected_amount": 1000000,
        "currency": "INR",
        "category_id": expense_db["category"].id,
        "paying_account_id": expense_db["account"].id,
        "start_date": date(2027, 1, 31),
    }
    values.update(overrides)
    return ExpenseSchedule(**values)


def test_expense_schedule_create_and_retrieve(expense_db):
    schedule = make_schedule(expense_db)
    expense_db["schedules"].create(schedule)

    assert expense_db["schedules"].get_by_id(schedule.id) == schedule


def test_expense_schedule_missing_returns_none(expense_db):
    assert expense_db["schedules"].get_by_id("missing") is None


def test_expense_schedule_list_filters(expense_db):
    other_category = Category("Internet", CategoryType.EXPENSE)
    other_account = Account("Wallet", AccountType.WALLET)
    CategoryRepository(expense_db["connection"]).create(other_category)
    AccountRepository(expense_db["connection"]).create(other_account)

    active = make_schedule(expense_db, name="Electricity")
    other = make_schedule(
        expense_db,
        name="Internet",
        category_id=other_category.id,
        paying_account_id=other_account.id,
    )
    inactive = make_schedule(expense_db, name="Old Subscription", is_active=False)

    repo = expense_db["schedules"]
    for item in (active, other, inactive):
        repo.create(item)

    assert [s.id for s in repo.list_all(category_id=other_category.id)] == [other.id]
    assert [s.id for s in repo.list_all(paying_account_id=other_account.id)] == [
        other.id
    ]
    assert {s.id for s in repo.list_all(include_inactive=False)} == {
        active.id,
        other.id,
    }


def test_expense_schedule_update_preserves_creation_timestamp(expense_db):
    schedule = make_schedule(expense_db)
    repo = expense_db["schedules"]
    repo.create(schedule)

    updated = repo.update(
        replace(
            schedule,
            name="Updated Electricity",
            expected_amount=1200000,
        )
    )

    assert updated.name == "Updated Electricity"
    assert updated.expected_amount == 1200000
    assert updated.created_at == schedule.created_at


def test_expense_schedule_update_missing_raises(expense_db):
    schedule = make_schedule(expense_db)

    with pytest.raises(RecordNotFoundError):
        expense_db["schedules"].update(schedule)


def test_expense_schedule_reference_changes_rejected_after_occurrences(expense_db):
    schedule = make_schedule(expense_db)
    expense_db["schedules"].create(schedule)
    expense_db["occurrences"].generate_for_schedule(
        schedule.id,
        through_date=date(2027, 1, 31),
    )

    other_category = Category("Rent", CategoryType.EXPENSE)
    other_account = Account("Savings", AccountType.BANK)
    CategoryRepository(expense_db["connection"]).create(other_category)
    AccountRepository(expense_db["connection"]).create(other_account)

    for updated in (
        replace(schedule, category_id=other_category.id),
        replace(schedule, paying_account_id=other_account.id),
        replace(schedule, currency="JPY"),
    ):
        with pytest.raises(ValueError, match="after occurrences"):
            expense_db["schedules"].update(updated)


def test_generate_monthly_expense_occurrences_and_idempotency(expense_db):
    schedule = make_schedule(expense_db)
    expense_db["schedules"].create(schedule)

    repo = expense_db["occurrences"]
    first = repo.generate_for_schedule(schedule.id, through_date=date(2027, 4, 30))
    second = repo.generate_for_schedule(schedule.id, through_date=date(2027, 4, 30))

    assert [item.due_date for item in first] == [
        date(2027, 1, 31),
        date(2027, 2, 28),
        date(2027, 3, 31),
        date(2027, 4, 30),
    ]
    assert second == first


def test_generation_does_not_overwrite_existing_amount_snapshot(expense_db):
    schedule = make_schedule(expense_db, expected_amount=1000000)
    expense_db["schedules"].create(schedule)

    initial = expense_db["occurrences"].generate_for_schedule(
        schedule.id,
        through_date=date(2027, 1, 31),
    )[0]

    expense_db["schedules"].update(replace(schedule, expected_amount=1500000))

    generated = expense_db["occurrences"].generate_for_schedule(
        schedule.id,
        through_date=date(2027, 2, 28),
    )

    assert generated[0].id == initial.id
    assert generated[0].expected_amount == 1000000
    assert generated[1].expected_amount == 1500000


def test_generation_respects_end_date_and_inactive_schedule(expense_db):
    bounded = make_schedule(expense_db, end_date=date(2027, 3, 31))
    inactive = make_schedule(expense_db, name="Paused", is_active=False)
    expense_db["schedules"].create(bounded)
    expense_db["schedules"].create(inactive)

    results = expense_db["occurrences"].generate_for_schedule(
        bounded.id,
        through_date=date(2027, 12, 31),
    )
    assert [item.due_date for item in results] == [
        date(2027, 1, 31),
        date(2027, 2, 28),
        date(2027, 3, 31),
    ]

    assert (
        expense_db["occurrences"].generate_for_schedule(
            inactive.id,
            through_date=date(2027, 12, 31),
        )
        == []
    )


def test_generation_missing_schedule_raises(expense_db):
    with pytest.raises(RecordNotFoundError):
        expense_db["occurrences"].generate_for_schedule(
            "missing",
            through_date=date(2027, 1, 31),
        )


def test_occurrence_state_transitions_and_linked_payment_guard(expense_db):
    schedule = make_schedule(expense_db)
    expense_db["schedules"].create(schedule)
    occurrence = expense_db["occurrences"].generate_for_schedule(
        schedule.id,
        through_date=date(2027, 1, 31),
    )[0]

    skipped = expense_db["occurrences"].set_state(
        occurrence.id,
        ExpenseOccurrenceState.SKIPPED,
    )
    assert skipped.state == ExpenseOccurrenceState.SKIPPED

    reopened = expense_db["occurrences"].set_state(
        occurrence.id,
        ExpenseOccurrenceState.OPEN,
    )
    assert reopened.state == ExpenseOccurrenceState.OPEN

    expense_db["transactions"].create(
        Transaction(
            account_id=expense_db["account"].id,
            category_id=expense_db["category"].id,
            transaction_type=TransactionType.EXPENSE,
            amount=400000,
            currency="INR",
            transaction_date=occurrence.due_date,
            expense_occurrence_id=occurrence.id,
        )
    )

    with pytest.raises(ValueError, match="linked"):
        expense_db["occurrences"].set_state(
            occurrence.id,
            ExpenseOccurrenceState.CANCELLED,
        )


def test_list_active_expense_payments_excludes_reversed_entries(expense_db):
    schedule = make_schedule(expense_db)
    expense_db["schedules"].create(schedule)
    occurrence = expense_db["occurrences"].generate_for_schedule(
        schedule.id,
        through_date=date(2027, 1, 31),
    )[0]

    repo = expense_db["transactions"]
    first = Transaction(
        account_id=expense_db["account"].id,
        category_id=expense_db["category"].id,
        transaction_type=TransactionType.EXPENSE,
        amount=600000,
        currency="INR",
        transaction_date=date(2027, 1, 10),
        expense_occurrence_id=occurrence.id,
    )
    second = Transaction(
        account_id=expense_db["account"].id,
        category_id=expense_db["category"].id,
        transaction_type=TransactionType.EXPENSE,
        amount=400000,
        currency="INR",
        transaction_date=date(2027, 1, 15),
        expense_occurrence_id=occurrence.id,
    )
    repo.create(first)
    repo.create(second)

    reversal = Transaction(
        account_id=first.account_id,
        category_id=first.category_id,
        transaction_type=first.transaction_type,
        amount=first.amount,
        currency=first.currency,
        transaction_date=date(2027, 1, 16),
        reversal_of_id=first.id,
        expense_occurrence_id=occurrence.id,
    )
    repo.create(reversal, audit_reason="Duplicate payment")

    active = repo.list_active_expense_payments_for_occurrence(occurrence.id)
    assert active == [second]


def test_expense_occurrence_validation_rejects_mismatches(expense_db):
    schedule = make_schedule(expense_db)
    expense_db["schedules"].create(schedule)
    occurrence = expense_db["occurrences"].generate_for_schedule(
        schedule.id,
        through_date=date(2027, 1, 31),
    )[0]

    other_category = Category("Water", CategoryType.EXPENSE)
    yen_account = Account("Japan Bank", AccountType.BANK, currency="JPY")
    CategoryRepository(expense_db["connection"]).create(other_category)
    AccountRepository(expense_db["connection"]).create(yen_account)

    repo = expense_db["transactions"]

    with pytest.raises(RecordNotFoundError, match="Expense occurrence not found"):
        repo.create(
            Transaction(
                account_id=expense_db["account"].id,
                category_id=expense_db["category"].id,
                transaction_type=TransactionType.EXPENSE,
                amount=100000,
                currency="INR",
                transaction_date=date(2027, 1, 31),
                expense_occurrence_id="missing-occurrence",
            )
        )

    with pytest.raises(ValueError, match="currency"):
        repo.create(
            Transaction(
                account_id=yen_account.id,
                category_id=expense_db["category"].id,
                transaction_type=TransactionType.EXPENSE,
                amount=1000,
                currency="JPY",
                transaction_date=date(2027, 1, 31),
                expense_occurrence_id=occurrence.id,
            )
        )

    with pytest.raises(ValueError, match="category"):
        repo.create(
            Transaction(
                account_id=expense_db["account"].id,
                category_id=other_category.id,
                transaction_type=TransactionType.EXPENSE,
                amount=100000,
                currency="INR",
                transaction_date=date(2027, 1, 31),
                expense_occurrence_id=occurrence.id,
            )
        )
