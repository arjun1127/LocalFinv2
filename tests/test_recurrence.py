from datetime import UTC, date, datetime
from typing import Any

import pytest

from localfin.core.models.expense import (
    ExpenseFrequency,
    ExpenseSchedule,
)
from localfin.core.models.income import (
    IncomeFrequency,
    IncomeSchedule,
)
from localfin.core.services.recurrence import generate_due_dates


def make_schedule(**overrides):
    values = {
        "income_source_id": "source-001",
        "name": "Monthly Salary",
        "frequency": IncomeFrequency.MONTHLY,
        "expected_amount": 5000000,
        "currency": "INR",
        "category_id": "category-001",
        "receiving_account_id": "account-001",
        "start_date": date(2027, 1, 1),
    }
    values.update(overrides)
    return IncomeSchedule(**values)


def make_expense_schedule(**overrides):
    values = {
        "name": "Monthly Electricity",
        "frequency": ExpenseFrequency.MONTHLY,
        "expected_amount": 250000,
        "currency": "INR",
        "category_id": "category-002",
        "paying_account_id": "account-001",
        "start_date": date(2027, 1, 31),
    }
    values.update(overrides)
    return ExpenseSchedule(**values)


def test_weekly_recurrence():
    schedule = make_schedule(
        frequency=IncomeFrequency.WEEKLY,
        start_date=date(2027, 1, 4),
    )

    result = generate_due_dates(
        schedule,
        through_date=date(2027, 1, 25),
    )

    assert result == [
        date(2027, 1, 4),
        date(2027, 1, 11),
        date(2027, 1, 18),
        date(2027, 1, 25),
    ]


def test_biweekly_recurrence():
    schedule = make_schedule(
        frequency=IncomeFrequency.WEEKLY,
        interval_count=2,
        start_date=date(2027, 1, 4),
    )

    result = generate_due_dates(
        schedule,
        through_date=date(2027, 2, 1),
    )

    assert result == [
        date(2027, 1, 4),
        date(2027, 1, 18),
        date(2027, 2, 1),
    ]


def test_monthly_recurrence():
    schedule = make_schedule(
        start_date=date(2027, 1, 15),
    )

    result = generate_due_dates(
        schedule,
        through_date=date(2027, 4, 30),
    )

    assert result == [
        date(2027, 1, 15),
        date(2027, 2, 15),
        date(2027, 3, 15),
        date(2027, 4, 15),
    ]


def test_month_end_recurrence_does_not_drift():
    schedule = make_schedule(
        start_date=date(2027, 1, 31),
    )

    result = generate_due_dates(
        schedule,
        through_date=date(2027, 5, 31),
    )

    assert result == [
        date(2027, 1, 31),
        date(2027, 2, 28),
        date(2027, 3, 31),
        date(2027, 4, 30),
        date(2027, 5, 31),
    ]


def test_quarterly_recurrence_from_month_end():
    schedule = make_schedule(
        frequency=IncomeFrequency.MONTHLY,
        interval_count=3,
        start_date=date(2027, 1, 31),
    )

    result = generate_due_dates(
        schedule,
        through_date=date(2027, 12, 31),
    )

    assert result == [
        date(2027, 1, 31),
        date(2027, 4, 30),
        date(2027, 7, 31),
        date(2027, 10, 31),
    ]


def test_yearly_recurrence():
    schedule = make_schedule(
        frequency=IncomeFrequency.YEARLY,
        start_date=date(2027, 3, 15),
    )

    result = generate_due_dates(
        schedule,
        through_date=date(2030, 12, 31),
    )

    assert result == [
        date(2027, 3, 15),
        date(2028, 3, 15),
        date(2029, 3, 15),
        date(2030, 3, 15),
    ]


def test_leap_day_yearly_recurrence_recovers_anchor():
    schedule = make_schedule(
        frequency=IncomeFrequency.YEARLY,
        start_date=date(2028, 2, 29),
    )

    result = generate_due_dates(
        schedule,
        through_date=date(2032, 3, 1),
    )

    assert result == [
        date(2028, 2, 29),
        date(2029, 2, 28),
        date(2030, 2, 28),
        date(2031, 2, 28),
        date(2032, 2, 29),
    ]


def test_one_time_schedule_generates_only_start_date():
    schedule = make_schedule(
        frequency=IncomeFrequency.ONCE,
        start_date=date(2027, 1, 20),
    )

    result = generate_due_dates(
        schedule,
        through_date=date(2027, 12, 31),
    )

    assert result == [date(2027, 1, 20)]


def test_one_time_schedule_outside_range_returns_empty():
    schedule = make_schedule(
        frequency=IncomeFrequency.ONCE,
        start_date=date(2027, 1, 20),
    )

    result = generate_due_dates(
        schedule,
        from_date=date(2027, 1, 21),
        through_date=date(2027, 12, 31),
    )

    assert result == []


def test_from_date_returns_only_dates_in_requested_range():
    schedule = make_schedule(
        start_date=date(2027, 1, 31),
    )

    result = generate_due_dates(
        schedule,
        from_date=date(2027, 3, 1),
        through_date=date(2027, 5, 31),
    )

    assert result == [
        date(2027, 3, 31),
        date(2027, 4, 30),
        date(2027, 5, 31),
    ]


def test_from_date_does_not_change_recurrence_anchor():
    schedule = make_schedule(
        start_date=date(2027, 1, 31),
    )

    result = generate_due_dates(
        schedule,
        from_date=date(2027, 2, 1),
        through_date=date(2027, 4, 30),
    )

    assert result == [
        date(2027, 2, 28),
        date(2027, 3, 31),
        date(2027, 4, 30),
    ]


def test_schedule_end_date_is_inclusive():
    schedule = make_schedule(
        start_date=date(2027, 1, 31),
        end_date=date(2027, 3, 31),
    )

    result = generate_due_dates(
        schedule,
        through_date=date(2027, 12, 31),
    )

    assert result == [
        date(2027, 1, 31),
        date(2027, 2, 28),
        date(2027, 3, 31),
    ]


def test_inactive_schedule_generates_no_dates():
    schedule = make_schedule(is_active=False)

    assert (
        generate_due_dates(
            schedule,
            through_date=date(2027, 12, 31),
        )
        == []
    )


def test_date_range_before_schedule_returns_empty():
    schedule = make_schedule(
        start_date=date(2027, 6, 1),
    )

    assert (
        generate_due_dates(
            schedule,
            through_date=date(2027, 5, 31),
        )
        == []
    )


def test_invalid_date_range_rejected():
    schedule = make_schedule()

    with pytest.raises(ValueError):
        generate_due_dates(
            schedule,
            from_date=date(2027, 3, 1),
            through_date=date(2027, 2, 1),
        )


def test_datetime_rejected_as_from_date():
    schedule = make_schedule()

    with pytest.raises(TypeError):
        generate_due_dates(
            schedule,
            from_date=datetime(2027, 1, 1, tzinfo=UTC),
            through_date=date(2027, 12, 31),
        )


def test_datetime_rejected_as_through_date():
    schedule = make_schedule()

    with pytest.raises(TypeError):
        generate_due_dates(
            schedule,
            through_date=datetime(2027, 12, 31, tzinfo=UTC),
        )


def test_invalid_schedule_type_rejected():
    invalid_schedule: Any = "not-a-schedule"

    with pytest.raises(TypeError):
        generate_due_dates(
            invalid_schedule,
            through_date=date(2027, 12, 31),
        )


def test_expense_monthly_recurrence():
    schedule = make_expense_schedule()

    result = generate_due_dates(
        schedule,
        through_date=date(2027, 5, 31),
    )

    assert result == [
        date(2027, 1, 31),
        date(2027, 2, 28),
        date(2027, 3, 31),
        date(2027, 4, 30),
        date(2027, 5, 31),
    ]


def test_expense_weekly_recurrence():
    schedule = make_expense_schedule(
        frequency=ExpenseFrequency.WEEKLY,
        start_date=date(2027, 1, 4),
    )

    result = generate_due_dates(
        schedule,
        through_date=date(2027, 1, 25),
    )

    assert result == [
        date(2027, 1, 4),
        date(2027, 1, 11),
        date(2027, 1, 18),
        date(2027, 1, 25),
    ]


def test_expense_yearly_recurrence():
    schedule = make_expense_schedule(
        frequency=ExpenseFrequency.YEARLY,
        start_date=date(2028, 2, 29),
    )

    result = generate_due_dates(
        schedule,
        through_date=date(2032, 3, 1),
    )

    assert result == [
        date(2028, 2, 29),
        date(2029, 2, 28),
        date(2030, 2, 28),
        date(2031, 2, 28),
        date(2032, 2, 29),
    ]


def test_expense_one_time_recurrence():
    schedule = make_expense_schedule(
        frequency=ExpenseFrequency.ONCE,
        start_date=date(2027, 3, 15),
    )

    result = generate_due_dates(
        schedule,
        through_date=date(2027, 12, 31),
    )

    assert result == [date(2027, 3, 15)]


def test_inactive_expense_schedule_generates_no_dates():
    schedule = make_expense_schedule(is_active=False)

    assert (
        generate_due_dates(
            schedule,
            through_date=date(2027, 12, 31),
        )
        == []
    )


def test_expense_schedule_end_date_is_inclusive():
    schedule = make_expense_schedule(
        start_date=date(2027, 1, 1),
        end_date=date(2027, 3, 1),
    )

    result = generate_due_dates(
        schedule,
        through_date=date(2027, 12, 31),
    )

    assert result == [
        date(2027, 1, 1),
        date(2027, 2, 1),
        date(2027, 3, 1),
    ]
