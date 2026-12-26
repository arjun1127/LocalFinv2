import sqlite3
from dataclasses import replace
from datetime import date

import pytest

from localfin.core.models.account import Account, AccountType
from localfin.core.models.category import Category, CategoryType
from localfin.core.models.income import (
    IncomeFrequency,
    IncomeOccurrenceState,
    IncomeSchedule,
    IncomeSource,
    IncomeSourceType,
)
from localfin.core.models.transaction import Transaction, TransactionType
from localfin.db.migrations import run_migrations
from localfin.db.repositories.accounts import AccountRepository
from localfin.db.repositories.categories import CategoryRepository
from localfin.db.repositories.errors import RecordNotFoundError
from localfin.db.repositories.income import (
    IncomeOccurrenceRepository,
    IncomeScheduleRepository,
    IncomeSourceRepository,
)
from localfin.db.repositories.transactions import TransactionRepository


@pytest.fixture
def income_db():
    connection = sqlite3.connect(":memory:")
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")

    run_migrations(connection)

    account = Account("Main Bank", AccountType.BANK)
    category = Category("Salary", CategoryType.INCOME)

    AccountRepository(connection).create(account)
    CategoryRepository(connection).create(category)

    sources = IncomeSourceRepository(connection)
    schedules = IncomeScheduleRepository(connection)
    occurrences = IncomeOccurrenceRepository(connection)

    source = IncomeSource(
        name="Example Employer",
        source_type=IncomeSourceType.EMPLOYMENT,
    )
    sources.create(source)

    yield {
        "connection": connection,
        "account": account,
        "category": category,
        "source": source,
        "sources": sources,
        "schedules": schedules,
        "occurrences": occurrences,
        "transactions": TransactionRepository(connection),
    }

    connection.close()


def make_schedule(income_db, **overrides):
    values = {
        "income_source_id": income_db["source"].id,
        "name": "Monthly Salary",
        "frequency": IncomeFrequency.MONTHLY,
        "expected_amount": 5000000,
        "currency": "INR",
        "category_id": income_db["category"].id,
        "receiving_account_id": income_db["account"].id,
        "start_date": date(2027, 1, 31),
    }
    values.update(overrides)

    return IncomeSchedule(**values)


# ---------------------------------------------------------
# Income source repository
# ---------------------------------------------------------


def test_income_source_create_and_retrieve(income_db):
    source = income_db["source"]
    retrieved = income_db["sources"].get_by_id(source.id)

    assert retrieved == source


def test_income_source_missing_returns_none(income_db):
    assert income_db["sources"].get_by_id("missing") is None


def test_income_source_list_excludes_inactive(income_db):
    inactive = IncomeSource(
        "Old Employer",
        IncomeSourceType.EMPLOYMENT,
        is_active=False,
    )
    income_db["sources"].create(inactive)

    results = income_db["sources"].list_all(include_inactive=False)

    assert len(results) == 1
    assert results[0].id == income_db["source"].id


def test_income_source_update(income_db):
    original = income_db["source"]

    updated = replace(
        original,
        name="Updated Employer",
        description="Primary income source",
    )

    result = income_db["sources"].update(updated)

    assert result.name == "Updated Employer"
    assert result.description == "Primary income source"
    assert result.created_at == original.created_at


def test_income_source_update_missing_raises(income_db):
    missing = IncomeSource(
        name="Missing Employer",
        source_type=IncomeSourceType.EMPLOYMENT,
        id="missing-source",
    )

    with pytest.raises(RecordNotFoundError):
        income_db["sources"].update(missing)


# ---------------------------------------------------------
# Income schedule repository
# ---------------------------------------------------------


def test_income_schedule_create_and_retrieve(income_db):
    schedule = make_schedule(income_db)

    income_db["schedules"].create(schedule)

    assert income_db["schedules"].get_by_id(schedule.id) == schedule


def test_income_schedule_missing_returns_none(income_db):
    assert income_db["schedules"].get_by_id("missing") is None


def test_income_schedule_list_by_source(income_db):
    first = make_schedule(income_db, name="Salary")

    second = make_schedule(
        income_db,
        name="Annual Bonus",
        frequency=IncomeFrequency.YEARLY,
        expected_amount=10000000,
        start_date=date(2027, 12, 31),
    )

    income_db["schedules"].create(first)
    income_db["schedules"].create(second)

    results = income_db["schedules"].list_all(
        income_source_id=income_db["source"].id,
    )

    assert {item.id for item in results} == {first.id, second.id}


def test_income_schedule_update_preserves_creation_timestamp(income_db):
    original = make_schedule(income_db)

    income_db["schedules"].create(original)

    updated = replace(
        original,
        name="Revised Monthly Salary",
        expected_amount=6000000,
    )

    result = income_db["schedules"].update(updated)

    assert result.name == "Revised Monthly Salary"
    assert result.expected_amount == 6000000
    assert result.created_at == original.created_at


def test_income_schedule_rejects_currency_change_after_occurrences(
    income_db,
):
    schedule = make_schedule(income_db)
    income_db["schedules"].create(schedule)

    income_db["occurrences"].generate_for_schedule(
        schedule.id,
        through_date=date(2027, 1, 31),
    )

    updated = replace(schedule, currency="JPY")

    with pytest.raises(ValueError, match="currency"):
        income_db["schedules"].update(updated)


def test_income_source_cannot_be_deactivated_with_active_schedules(
    income_db,
):
    schedule = make_schedule(income_db)
    income_db["schedules"].create(schedule)

    inactive_source = replace(
        income_db["source"],
        is_active=False,
    )

    with pytest.raises(ValueError, match="active schedules"):
        income_db["sources"].update(inactive_source)


def test_schedule_can_be_deactivated_without_deleting_history(income_db):
    schedule = make_schedule(income_db)
    income_db["schedules"].create(schedule)

    income_db["occurrences"].generate_for_schedule(
        schedule.id,
        through_date=date(2027, 3, 31),
    )

    income_db["schedules"].update(replace(schedule, is_active=False))

    assert income_db["schedules"].get_by_id(schedule.id).is_active is False

    # Existing occurrences remain accessible.
    assert len(income_db["occurrences"].list_for_schedule(schedule.id)) == 3


# ---------------------------------------------------------
# Income occurrence repository
# ---------------------------------------------------------


def test_generate_monthly_occurrences(income_db):
    schedule = make_schedule(income_db)
    income_db["schedules"].create(schedule)

    results = income_db["occurrences"].generate_for_schedule(
        schedule.id,
        through_date=date(2027, 5, 31),
    )

    assert [item.due_date for item in results] == [
        date(2027, 1, 31),
        date(2027, 2, 28),
        date(2027, 3, 31),
        date(2027, 4, 30),
        date(2027, 5, 31),
    ]


def test_occurrence_generation_is_idempotent(income_db):
    schedule = make_schedule(income_db)
    income_db["schedules"].create(schedule)

    repository = income_db["occurrences"]

    first = repository.generate_for_schedule(
        schedule.id,
        through_date=date(2027, 4, 30),
    )

    second = repository.generate_for_schedule(
        schedule.id,
        through_date=date(2027, 4, 30),
    )

    assert len(first) == len(second) == 4
    assert [item.id for item in first] == [item.id for item in second]


def test_generation_does_not_overwrite_existing_amount_snapshots(
    income_db,
):
    schedule = make_schedule(income_db)
    income_db["schedules"].create(schedule)

    repository = income_db["occurrences"]

    first = repository.generate_for_schedule(
        schedule.id,
        through_date=date(2027, 3, 31),
    )

    original_ids = {item.id for item in first}

    updated_schedule = replace(
        schedule,
        expected_amount=6000000,
    )
    income_db["schedules"].update(updated_schedule)

    results = repository.generate_for_schedule(
        schedule.id,
        through_date=date(2027, 5, 31),
    )

    assert len(results) == 5

    old_occurrences = [item for item in results if item.id in original_ids]
    new_occurrences = [item for item in results if item.id not in original_ids]

    assert all(item.expected_amount == 5000000 for item in old_occurrences)
    assert all(item.expected_amount == 6000000 for item in new_occurrences)


def test_occurrence_generation_respects_from_date(income_db):
    schedule = make_schedule(income_db)
    income_db["schedules"].create(schedule)

    results = income_db["occurrences"].generate_for_schedule(
        schedule.id,
        from_date=date(2027, 3, 1),
        through_date=date(2027, 5, 31),
    )

    assert [item.due_date for item in results] == [
        date(2027, 3, 31),
        date(2027, 4, 30),
        date(2027, 5, 31),
    ]


def test_generation_inactive_schedule_returns_empty(income_db):
    schedule = make_schedule(income_db, is_active=False)
    income_db["schedules"].create(schedule)

    results = income_db["occurrences"].generate_for_schedule(
        schedule.id,
        through_date=date(2027, 5, 31),
    )

    assert results == []


def test_generation_missing_schedule_raises(income_db):
    with pytest.raises(RecordNotFoundError):
        income_db["occurrences"].generate_for_schedule(
            "missing",
            through_date=date(2027, 5, 31),
        )


def test_occurrence_retrieval_by_schedule_and_date(income_db):
    schedule = make_schedule(income_db)
    income_db["schedules"].create(schedule)

    income_db["occurrences"].generate_for_schedule(
        schedule.id,
        through_date=date(2027, 3, 31),
    )

    occurrence = income_db["occurrences"].get_by_schedule_and_date(
        schedule.id,
        date(2027, 2, 28),
    )

    assert occurrence is not None
    assert occurrence.due_date == date(2027, 2, 28)


def test_occurrence_list_filters_by_date(income_db):
    schedule = make_schedule(income_db)
    income_db["schedules"].create(schedule)

    repository = income_db["occurrences"]

    repository.generate_for_schedule(
        schedule.id,
        through_date=date(2027, 5, 31),
    )

    results = repository.list_for_schedule(
        schedule.id,
        from_date=date(2027, 3, 1),
        through_date=date(2027, 4, 30),
    )

    assert [item.due_date for item in results] == [
        date(2027, 3, 31),
        date(2027, 4, 30),
    ]


def test_occurrence_can_be_skipped(income_db):
    schedule = make_schedule(income_db)
    income_db["schedules"].create(schedule)

    occurrence = income_db["occurrences"].generate_for_schedule(
        schedule.id,
        through_date=date(2027, 1, 31),
    )[0]

    updated = income_db["occurrences"].set_state(
        occurrence.id,
        IncomeOccurrenceState.SKIPPED,
    )

    assert updated.state == IncomeOccurrenceState.SKIPPED


def test_occurrence_can_be_reopened(income_db):
    schedule = make_schedule(income_db)
    income_db["schedules"].create(schedule)

    repository = income_db["occurrences"]

    occurrence = repository.generate_for_schedule(
        schedule.id,
        through_date=date(2027, 1, 31),
    )[0]

    repository.set_state(
        occurrence.id,
        IncomeOccurrenceState.SKIPPED,
    )

    reopened = repository.set_state(
        occurrence.id,
        IncomeOccurrenceState.OPEN,
    )

    assert reopened.state == IncomeOccurrenceState.OPEN


def test_occurrence_state_cannot_change_after_linked_payment(income_db):
    schedule = make_schedule(income_db)
    income_db["schedules"].create(schedule)

    occurrence = income_db["occurrences"].generate_for_schedule(
        schedule.id,
        through_date=date(2027, 1, 31),
    )[0]

    transaction = Transaction(
        account_id=income_db["account"].id,
        category_id=income_db["category"].id,
        transaction_type=TransactionType.INCOME,
        amount=3000000,
        currency="INR",
        transaction_date=occurrence.due_date,
        income_source_id=income_db["source"].id,
        income_occurrence_id=occurrence.id,
    )

    income_db["transactions"].create(transaction)

    with pytest.raises(ValueError, match="linked"):
        income_db["occurrences"].set_state(
            occurrence.id,
            IncomeOccurrenceState.SKIPPED,
        )


def test_schedule_reference_changes_rejected_after_occurrences(income_db):
    schedule = make_schedule(income_db)
    income_db["schedules"].create(schedule)

    income_db["occurrences"].generate_for_schedule(
        schedule.id,
        through_date=date(2027, 1, 31),
    )

    another_category = Category(
        "Other Income",
        CategoryType.INCOME,
    )
    CategoryRepository(income_db["connection"]).create(another_category)

    updated = replace(schedule, category_id=another_category.id)

    with pytest.raises(ValueError, match="after occurrences"):
        income_db["schedules"].update(updated)


def test_occurrence_generation_is_bounded_by_schedule_end(income_db):
    schedule = make_schedule(
        income_db,
        end_date=date(2027, 3, 31),
    )
    income_db["schedules"].create(schedule)

    results = income_db["occurrences"].generate_for_schedule(
        schedule.id,
        through_date=date(2027, 12, 31),
    )

    assert [item.due_date for item in results] == [
        date(2027, 1, 31),
        date(2027, 2, 28),
        date(2027, 3, 31),
    ]
