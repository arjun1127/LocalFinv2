from datetime import UTC, date, datetime
from typing import Any

import pytest

from localfin.core.models.income import (
    IncomeFrequency,
    IncomeOccurrence,
    IncomeOccurrenceState,
    IncomePaymentStatus,
    IncomeSchedule,
    IncomeSource,
    IncomeSourceType,
)
from localfin.core.models.transaction import Transaction, TransactionType


def make_schedule(**overrides):
    values = {
        "income_source_id": "source-001",
        "name": "Monthly Salary",
        "frequency": IncomeFrequency.MONTHLY,
        "expected_amount": 5000000,
        "currency": "INR",
        "category_id": "category-001",
        "receiving_account_id": "account-001",
        "start_date": date(2026, 12, 1),
    }
    values.update(overrides)
    return IncomeSchedule(**values)


def make_occurrence(**overrides):
    values = {
        "schedule_id": "schedule-001",
        "due_date": date(2026, 12, 31),
        "expected_amount": 5000000,
        "currency": "INR",
    }
    values.update(overrides)
    return IncomeOccurrence(**values)


# Income source tests


def test_create_income_source():
    source = IncomeSource(
        name="Example Employer",
        source_type=IncomeSourceType.EMPLOYMENT,
    )

    assert source.name == "Example Employer"
    assert source.source_type == IncomeSourceType.EMPLOYMENT
    assert source.is_active is True


def test_income_source_gets_unique_id():
    first = IncomeSource("Employer A", IncomeSourceType.EMPLOYMENT)
    second = IncomeSource("Client B", IncomeSourceType.FREELANCE)

    assert first.id != second.id


def test_income_source_gets_timezone_aware_timestamp():
    source = IncomeSource("Employer", IncomeSourceType.EMPLOYMENT)

    assert source.created_at is not None
    assert source.created_at.tzinfo is not None


def test_empty_income_source_name_rejected():
    with pytest.raises(ValueError):
        IncomeSource(" ", IncomeSourceType.EMPLOYMENT)


def test_invalid_income_source_type_rejected():
    invalid_source_type: Any = "employment"

    with pytest.raises(TypeError):
        IncomeSource("Employer", invalid_source_type)


def test_invalid_income_source_active_flag_rejected():
    invalid_is_active: Any = 1

    with pytest.raises(TypeError):
        IncomeSource(
            "Employer",
            IncomeSourceType.EMPLOYMENT,
            is_active=invalid_is_active,
        )


def test_naive_income_source_timestamp_rejected():
    with pytest.raises(ValueError):
        IncomeSource(
            "Employer",
            IncomeSourceType.EMPLOYMENT,
            created_at=datetime(2026, 12, 1),
        )


# Income schedule tests


def test_create_monthly_income_schedule():
    schedule = make_schedule()

    assert schedule.frequency == IncomeFrequency.MONTHLY
    assert schedule.expected_amount == 5000000
    assert schedule.currency == "INR"
    assert schedule.interval_count == 1


def test_create_biweekly_income_schedule():
    schedule = make_schedule(
        frequency=IncomeFrequency.WEEKLY,
        interval_count=2,
    )

    assert schedule.interval_count == 2


def test_create_quarterly_income_schedule():
    schedule = make_schedule(
        frequency=IncomeFrequency.MONTHLY,
        interval_count=3,
    )

    assert schedule.interval_count == 3


def test_create_one_time_income_schedule():
    schedule = make_schedule(
        frequency=IncomeFrequency.ONCE,
        interval_count=1,
    )

    assert schedule.frequency == IncomeFrequency.ONCE


def test_one_time_schedule_rejects_interval_greater_than_one():
    with pytest.raises(ValueError):
        make_schedule(
            frequency=IncomeFrequency.ONCE,
            interval_count=2,
        )


def test_income_schedule_rejects_float_amount():
    with pytest.raises(TypeError):
        make_schedule(expected_amount=50000.50)


def test_income_schedule_rejects_boolean_amount():
    with pytest.raises(TypeError):
        make_schedule(expected_amount=True)


def test_income_schedule_rejects_zero_amount():
    with pytest.raises(ValueError):
        make_schedule(expected_amount=0)


def test_income_schedule_rejects_invalid_currency():
    with pytest.raises(ValueError):
        make_schedule(currency="XYZ")


def test_income_schedule_rejects_invalid_interval():
    with pytest.raises(ValueError):
        make_schedule(interval_count=0)


def test_income_schedule_rejects_boolean_interval():
    with pytest.raises(TypeError):
        make_schedule(interval_count=True)


def test_income_schedule_rejects_end_date_before_start_date():
    with pytest.raises(ValueError):
        make_schedule(
            start_date=date(2026, 12, 20),
            end_date=date(2026, 12, 10),
        )


def test_income_schedule_rejects_datetime_as_start_date():
    with pytest.raises(TypeError):
        make_schedule(start_date=datetime(2026, 12, 1, tzinfo=UTC))


def test_income_schedule_is_immutable():
    schedule = make_schedule()
    target: Any = schedule

    with pytest.raises(AttributeError):
        target.expected_amount = 6000000


# Income occurrence tests


def test_create_income_occurrence():
    occurrence = make_occurrence()

    assert occurrence.schedule_id == "schedule-001"
    assert occurrence.expected_amount == 5000000
    assert occurrence.state == IncomeOccurrenceState.OPEN


def test_income_occurrence_generates_unique_id():
    first = make_occurrence()
    second = make_occurrence()

    assert first.id != second.id


def test_income_occurrence_is_immutable():
    occurrence = make_occurrence()
    target: Any = occurrence

    with pytest.raises(AttributeError):
        target.expected_amount = 6000000


@pytest.mark.parametrize(
    ("as_of", "received", "expected_status"),
    [
        (
            date(2026, 12, 20),
            0,
            IncomePaymentStatus.UPCOMING,
        ),
        (
            date(2026, 12, 31),
            0,
            IncomePaymentStatus.DUE,
        ),
        (
            date(2027, 1, 5),
            0,
            IncomePaymentStatus.OVERDUE,
        ),
        (
            date(2026, 12, 31),
            2000000,
            IncomePaymentStatus.PARTIALLY_RECEIVED,
        ),
        (
            date(2026, 12, 31),
            5000000,
            IncomePaymentStatus.RECEIVED,
        ),
        (
            date(2026, 12, 31),
            6000000,
            IncomePaymentStatus.RECEIVED,
        ),
    ],
)
def test_income_payment_status(
    as_of,
    received,
    expected_status,
):
    occurrence = make_occurrence()

    assert (
        occurrence.payment_status(
            received,
            as_of=as_of,
        )
        == expected_status
    )


def test_skipped_occurrence_status():
    occurrence = make_occurrence(
        state=IncomeOccurrenceState.SKIPPED,
    )

    assert (
        occurrence.payment_status(
            0,
            as_of=date(2027, 1, 5),
        )
        == IncomePaymentStatus.SKIPPED
    )


def test_cancelled_occurrence_status():
    occurrence = make_occurrence(
        state=IncomeOccurrenceState.CANCELLED,
    )

    assert (
        occurrence.payment_status(
            0,
            as_of=date(2027, 1, 5),
        )
        == IncomePaymentStatus.CANCELLED
    )


def test_negative_received_amount_rejected():
    occurrence = make_occurrence()

    with pytest.raises(ValueError):
        occurrence.payment_status(
            -100,
            as_of=date(2026, 12, 31),
        )


def test_datetime_rejected_as_status_date():
    occurrence = make_occurrence()

    with pytest.raises(TypeError):
        occurrence.payment_status(
            0,
            as_of=datetime(2026, 12, 31, tzinfo=UTC),
        )


# Transaction-income linkage tests


def test_income_transaction_can_reference_source_and_occurrence():
    transaction = Transaction(
        account_id="account-001",
        transaction_type=TransactionType.INCOME,
        amount=3000000,
        currency="INR",
        transaction_date=date(2026, 12, 31),
        category_id="category-001",
        income_source_id="source-001",
        income_occurrence_id="occurrence-001",
    )

    assert transaction.income_source_id == "source-001"
    assert transaction.income_occurrence_id == "occurrence-001"


def test_income_occurrence_requires_income_source():
    with pytest.raises(ValueError):
        Transaction(
            account_id="account-001",
            transaction_type=TransactionType.INCOME,
            amount=3000000,
            currency="INR",
            transaction_date=date(2026, 12, 31),
            income_occurrence_id="occurrence-001",
        )


def test_expense_cannot_reference_income_source():
    with pytest.raises(ValueError):
        Transaction(
            account_id="account-001",
            transaction_type=TransactionType.EXPENSE,
            amount=10000,
            currency="INR",
            transaction_date=date(2026, 12, 31),
            income_source_id="source-001",
        )


def test_transfer_cannot_reference_income_occurrence():
    with pytest.raises(ValueError):
        Transaction(
            account_id="account-001",
            destination_account_id="account-002",
            transaction_type=TransactionType.TRANSFER,
            amount=10000,
            currency="INR",
            transaction_date=date(2026, 12, 31),
            income_source_id="source-001",
            income_occurrence_id="occurrence-001",
        )
