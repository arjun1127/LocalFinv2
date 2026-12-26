from datetime import date

import pytest

from localfin.core.models.expense import (
    ExpenseFrequency,
    ExpenseOccurrence,
    ExpenseOccurrenceState,
    ExpensePaymentStatus,
    ExpenseSchedule,
)


@pytest.fixture
def schedule():
    return ExpenseSchedule(
        name="Electricity Bill",
        frequency=ExpenseFrequency.MONTHLY,
        expected_amount=1_000_000,
        currency="INR",
        category_id="utilities",
        paying_account_id="bank-account",
        start_date=date(2026, 1, 10),
    )


@pytest.fixture
def occurrence():
    return ExpenseOccurrence(
        schedule_id="schedule-1",
        due_date=date(2026, 1, 10),
        expected_amount=1_000_000,
        currency="INR",
    )


def test_schedule_creation(schedule):
    assert schedule.name == "Electricity Bill"
    assert schedule.frequency == ExpenseFrequency.MONTHLY
    assert schedule.expected_amount == 1_000_000
    assert schedule.is_active is True
    assert schedule.created_at is not None


def test_occurrence_creation(occurrence):
    assert occurrence.state == ExpenseOccurrenceState.OPEN
    assert occurrence.expected_amount == 1_000_000
    assert occurrence.created_at is not None


def test_upcoming_expense_status(occurrence):
    assert (
        occurrence.payment_status(
            0,
            as_of=date(2026, 1, 5),
        )
        == ExpensePaymentStatus.UPCOMING
    )


def test_due_expense_status(occurrence):
    assert (
        occurrence.payment_status(
            0,
            as_of=date(2026, 1, 10),
        )
        == ExpensePaymentStatus.DUE
    )


def test_overdue_expense_status(occurrence):
    assert (
        occurrence.payment_status(
            0,
            as_of=date(2026, 1, 15),
        )
        == ExpensePaymentStatus.OVERDUE
    )


def test_partial_payment_status(occurrence):
    assert (
        occurrence.payment_status(
            600_000,
            as_of=date(2026, 1, 15),
        )
        == ExpensePaymentStatus.PARTIALLY_PAID
    )


def test_multiple_payments_reach_paid_status(occurrence):
    first_payment = 600_000
    second_payment = 400_000

    assert (
        occurrence.payment_status(
            first_payment + second_payment,
            as_of=date(2026, 1, 15),
        )
        == ExpensePaymentStatus.PAID
    )


def test_overpayment_is_paid(occurrence):
    assert (
        occurrence.payment_status(
            1_200_000,
            as_of=date(2026, 1, 15),
        )
        == ExpensePaymentStatus.PAID
    )


def test_skipped_occurrence_status():
    occurrence = ExpenseOccurrence(
        schedule_id="schedule-1",
        due_date=date(2026, 1, 10),
        expected_amount=1_000_000,
        currency="INR",
        state=ExpenseOccurrenceState.SKIPPED,
    )

    assert (
        occurrence.payment_status(
            0,
            as_of=date(2026, 1, 15),
        )
        == ExpensePaymentStatus.SKIPPED
    )


def test_cancelled_occurrence_status():
    occurrence = ExpenseOccurrence(
        schedule_id="schedule-1",
        due_date=date(2026, 1, 10),
        expected_amount=1_000_000,
        currency="INR",
        state=ExpenseOccurrenceState.CANCELLED,
    )

    assert (
        occurrence.payment_status(
            0,
            as_of=date(2026, 1, 15),
        )
        == ExpensePaymentStatus.CANCELLED
    )


def test_rejects_zero_expected_amount():
    with pytest.raises(ValueError):
        ExpenseOccurrence(
            schedule_id="schedule-1",
            due_date=date(2026, 1, 10),
            expected_amount=0,
            currency="INR",
        )


def test_rejects_invalid_currency():
    with pytest.raises(ValueError):
        ExpenseOccurrence(
            schedule_id="schedule-1",
            due_date=date(2026, 1, 10),
            expected_amount=1_000,
            currency="INVALID",
        )


def test_rejects_negative_paid_amount(occurrence):
    with pytest.raises(ValueError):
        occurrence.payment_status(
            -100,
            as_of=date(2026, 1, 15),
        )
