import sqlite3
from datetime import UTC, date, datetime
from typing import Any

import pytest

from localfin.core.models.account import Account, AccountType
from localfin.core.models.category import Category, CategoryType
from localfin.core.models.expense import (
    ExpenseFrequency,
    ExpenseOccurrenceState,
    ExpensePaymentStatus,
)
from localfin.core.models.transaction import Transaction, TransactionType
from localfin.core.money import Money
from localfin.core.services.balance_service import BalanceService
from localfin.core.services.expense_service import ExpenseService
from localfin.core.services.finance_service import FinanceService
from localfin.db.migrations import run_migrations
from localfin.db.repositories.accounts import AccountRepository
from localfin.db.repositories.categories import CategoryRepository
from localfin.db.repositories.errors import RecordNotFoundError


@pytest.fixture
def expense_service_db():
    connection = sqlite3.connect(":memory:")
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")

    run_migrations(connection)

    main_bank = Account(
        "Main Bank",
        AccountType.BANK,
        currency="INR",
        opening_balance=5000000,
    )
    wallet = Account(
        "Wallet",
        AccountType.WALLET,
        currency="INR",
        opening_balance=1000000,
    )
    yen_bank = Account(
        "Japan Bank",
        AccountType.BANK,
        currency="JPY",
        opening_balance=50000,
    )
    utilities = Category("Electricity", CategoryType.EXPENSE)

    accounts = AccountRepository(connection)
    for account in (main_bank, wallet, yen_bank):
        accounts.create(account)
    CategoryRepository(connection).create(utilities)

    service = ExpenseService(connection)
    schedule = service.create_schedule(
        name="Electricity Bill",
        frequency=ExpenseFrequency.MONTHLY,
        expected_amount=Money.from_major("10000.00", "INR"),
        category_id=utilities.id,
        paying_account_id=main_bank.id,
        start_date=date(2027, 1, 10),
    )
    occurrence = service.generate_occurrences(
        schedule.id,
        through_date=date(2027, 1, 10),
    )[0]

    yield {
        "connection": connection,
        "service": service,
        "finance": FinanceService(connection),
        "balances": BalanceService(connection),
        "main_bank": main_bank,
        "wallet": wallet,
        "yen_bank": yen_bank,
        "utilities": utilities,
        "schedule": schedule,
        "occurrence": occurrence,
    }

    connection.close()


def test_expense_status_lifecycle_before_payments(expense_service_db):
    service = expense_service_db["service"]
    occurrence = expense_service_db["occurrence"]

    assert (
        service.get_payment_status(occurrence.id, as_of=date(2027, 1, 5))
        == ExpensePaymentStatus.UPCOMING
    )
    assert (
        service.get_payment_status(occurrence.id, as_of=date(2027, 1, 10))
        == ExpensePaymentStatus.DUE
    )
    assert (
        service.get_payment_status(occurrence.id, as_of=date(2027, 1, 15))
        == ExpensePaymentStatus.OVERDUE
    )


def test_multiple_partial_payments_reach_paid_status(expense_service_db):
    service = expense_service_db["service"]
    occurrence = expense_service_db["occurrence"]

    first = service.record_payment(
        occurrence.id,
        amount=Money.from_major("6000.00", "INR"),
        payment_date=date(2027, 1, 10),
        description="First installment",
    )
    assert first.expense_occurrence_id == occurrence.id
    assert service.get_paid_amount(occurrence.id) == Money.from_major("6000.00", "INR")
    assert service.get_remaining_amount(occurrence.id) == Money.from_major(
        "4000.00", "INR"
    )
    assert (
        service.get_payment_status(occurrence.id, as_of=date(2027, 1, 12))
        == ExpensePaymentStatus.PARTIALLY_PAID
    )

    service.record_payment(
        occurrence.id,
        amount=Money.from_major("4000.00", "INR"),
        payment_date=date(2027, 1, 12),
        paying_account_id=expense_service_db["wallet"].id,
        description="Second installment from wallet",
    )

    summary = service.get_occurrence_summary(occurrence.id, as_of=date(2027, 1, 12))
    assert summary.paid_amount == Money.from_major("10000.00", "INR")
    assert summary.remaining_amount == Money.from_major("0.00", "INR")
    assert summary.status == ExpensePaymentStatus.PAID
    assert summary.payment_count == 2

    assert expense_service_db["balances"].get_balance(
        expense_service_db["main_bank"].id
    ).balance == Money.from_major("44000.00", "INR")
    assert expense_service_db["balances"].get_balance(
        expense_service_db["wallet"].id
    ).balance == Money.from_major("6000.00", "INR")


def test_overpayment_marks_paid_with_zero_remaining(expense_service_db):
    service = expense_service_db["service"]
    occurrence = expense_service_db["occurrence"]

    service.record_payment(
        occurrence.id,
        amount=Money.from_major("12000.00", "INR"),
        payment_date=date(2027, 1, 10),
    )

    summary = service.get_occurrence_summary(occurrence.id, as_of=date(2027, 1, 10))
    assert summary.paid_amount == Money.from_major("12000.00", "INR")
    assert summary.remaining_amount == Money.from_major("0.00", "INR")
    assert summary.status == ExpensePaymentStatus.PAID


def test_reversal_reduces_paid_amount_and_restores_balance(expense_service_db):
    service = expense_service_db["service"]
    occurrence = expense_service_db["occurrence"]

    first = service.record_payment(
        occurrence.id,
        amount=Money.from_major("6000.00", "INR"),
        payment_date=date(2027, 1, 10),
    )
    service.record_payment(
        occurrence.id,
        amount=Money.from_major("4000.00", "INR"),
        payment_date=date(2027, 1, 11),
    )
    assert (
        service.get_payment_status(occurrence.id, as_of=date(2027, 1, 12))
        == ExpensePaymentStatus.PAID
    )

    reversal = expense_service_db["finance"].reverse_transaction(
        first.id,
        reason="Duplicate charge",
        reversal_date=date(2027, 1, 12),
    )
    assert reversal.expense_occurrence_id == occurrence.id

    summary = service.get_occurrence_summary(occurrence.id, as_of=date(2027, 1, 12))
    assert summary.paid_amount == Money.from_major("4000.00", "INR")
    assert summary.remaining_amount == Money.from_major("6000.00", "INR")
    assert summary.status == ExpensePaymentStatus.PARTIALLY_PAID
    assert summary.payment_count == 1
    assert expense_service_db["balances"].get_balance(
        expense_service_db["main_bank"].id
    ).balance == Money.from_major("46000.00", "INR")


def test_correction_preserves_expense_occurrence_linkage(expense_service_db):
    service = expense_service_db["service"]
    occurrence = expense_service_db["occurrence"]

    original = service.record_payment(
        occurrence.id,
        amount=Money.from_major("8000.00", "INR"),
        payment_date=date(2027, 1, 10),
    )
    replacement = Transaction(
        account_id=expense_service_db["main_bank"].id,
        category_id=expense_service_db["utilities"].id,
        transaction_type=TransactionType.EXPENSE,
        amount=1000000,
        currency="INR",
        transaction_date=date(2027, 1, 10),
        description="Corrected full bill payment",
    )

    reversal, corrected = expense_service_db["finance"].correct_transaction(
        original.id,
        replacement,
        reason="Receipt showed ₹10,000",
        correction_date=date(2027, 1, 11),
    )

    assert reversal.expense_occurrence_id == occurrence.id
    assert corrected.expense_occurrence_id == occurrence.id

    summary = service.get_occurrence_summary(occurrence.id, as_of=date(2027, 1, 12))
    assert summary.paid_amount == Money.from_major("10000.00", "INR")
    assert summary.remaining_amount == Money.from_major("0.00", "INR")
    assert summary.status == ExpensePaymentStatus.PAID
    assert summary.payment_count == 1
    assert expense_service_db["balances"].get_balance(
        expense_service_db["main_bank"].id
    ).balance == Money.from_major("40000.00", "INR")


def test_outstanding_expenses_and_totals_grouped_by_currency(expense_service_db):
    service = expense_service_db["service"]
    inr_occurrence = expense_service_db["occurrence"]

    service.record_payment(
        inr_occurrence.id,
        amount=Money.from_major("3500.00", "INR"),
        payment_date=date(2027, 1, 10),
    )

    jp_schedule = service.create_schedule(
        name="Tokyo Internet",
        frequency=ExpenseFrequency.MONTHLY,
        expected_amount=Money.from_major("5000", "JPY"),
        category_id=expense_service_db["utilities"].id,
        paying_account_id=expense_service_db["yen_bank"].id,
        start_date=date(2027, 1, 15),
    )
    service.generate_occurrences(jp_schedule.id, through_date=date(2027, 1, 15))

    skipped_schedule = service.create_schedule(
        name="Optional Club Fee",
        frequency=ExpenseFrequency.ONCE,
        expected_amount=Money.from_major("2000.00", "INR"),
        category_id=expense_service_db["utilities"].id,
        paying_account_id=expense_service_db["main_bank"].id,
        start_date=date(2027, 1, 20),
    )
    skipped_occurrence = service.generate_occurrences(
        skipped_schedule.id,
        through_date=date(2027, 1, 20),
    )[0]
    service.set_occurrence_state(
        skipped_occurrence.id,
        ExpenseOccurrenceState.SKIPPED,
    )

    outstanding = service.list_outstanding_expenses(as_of=date(2027, 1, 12))
    assert len(outstanding) == 2

    totals = service.get_outstanding_totals(as_of=date(2027, 1, 12))
    assert totals == {
        "INR": Money.from_major("6500.00", "INR"),
        "JPY": Money.from_major("5000", "JPY"),
    }


def test_record_payment_rejects_invalid_states_and_inputs(expense_service_db):
    service = expense_service_db["service"]
    occurrence = expense_service_db["occurrence"]
    bad_amount: Any = 500
    bad_date: Any = datetime(2027, 1, 10, tzinfo=UTC)

    with pytest.raises(TypeError, match="Money"):
        service.record_payment(
            occurrence.id,
            amount=bad_amount,
            payment_date=date(2027, 1, 10),
        )

    with pytest.raises(ValueError, match="greater than zero"):
        service.record_payment(
            occurrence.id,
            amount=Money.from_major("0", "INR"),
            payment_date=date(2027, 1, 10),
        )

    with pytest.raises(TypeError, match="date"):
        service.record_payment(
            occurrence.id,
            amount=Money.from_major("100.00", "INR"),
            payment_date=bad_date,
        )

    with pytest.raises(ValueError, match="currency"):
        service.record_payment(
            occurrence.id,
            amount=Money.from_major("100", "JPY"),
            payment_date=date(2027, 1, 10),
        )

    with pytest.raises(RecordNotFoundError):
        service.record_payment(
            "missing-occurrence",
            amount=Money.from_major("100.00", "INR"),
            payment_date=date(2027, 1, 10),
        )

    service.set_occurrence_state(occurrence.id, ExpenseOccurrenceState.SKIPPED)
    with pytest.raises(ValueError, match="skipped or cancelled"):
        service.record_payment(
            occurrence.id,
            amount=Money.from_major("100.00", "INR"),
            payment_date=date(2027, 1, 10),
        )
    assert service.get_remaining_amount(occurrence.id) == Money.from_major(
        "0.00", "INR"
    )


def test_expense_occurrence_generation_rolls_back_on_failure(
    expense_service_db,
    monkeypatch,
):
    service = expense_service_db["service"]
    schedule = expense_service_db["schedule"]
    connection = expense_service_db["connection"]
    occurrences_repo = service._occurrences

    original_get = occurrences_repo.get_by_schedule_and_date
    calls = 0

    def fail_on_second(schedule_id, due_date):
        nonlocal calls
        calls += 1
        if calls == 3:
            raise RuntimeError("Simulated occurrence failure")
        return original_get(schedule_id, due_date)

    monkeypatch.setattr(occurrences_repo, "get_by_schedule_and_date", fail_on_second)

    with pytest.raises(RuntimeError, match="Simulated occurrence failure"):
        service.generate_occurrences(
            schedule.id,
            from_date=date(2027, 2, 10),
            through_date=date(2027, 4, 10),
        )

    # Only the original January occurrence exists; Feb/Mar were rolled back.
    count = connection.execute(
        "SELECT COUNT(*) FROM expense_occurrences WHERE schedule_id = ?",
        (schedule.id,),
    ).fetchone()[0]
    assert count == 1


def test_expense_correction_rolls_back_if_reversal_fails(
    expense_service_db,
    monkeypatch,
):
    service = expense_service_db["service"]
    finance = expense_service_db["finance"]
    occurrence = expense_service_db["occurrence"]
    repository = finance._transactions

    original = service.record_payment(
        occurrence.id,
        amount=Money.from_major("4000.00", "INR"),
        payment_date=date(2027, 1, 10),
    )
    replacement = Transaction(
        account_id=expense_service_db["main_bank"].id,
        category_id=expense_service_db["utilities"].id,
        transaction_type=TransactionType.EXPENSE,
        amount=600000,
        currency="INR",
        transaction_date=date(2027, 1, 10),
    )

    original_create = repository.create

    def fail_on_reversal(transaction, *, audit_reason=None):
        if transaction.reversal_of_id is not None:
            raise RuntimeError("Simulated reversal failure")
        return original_create(transaction, audit_reason=audit_reason)

    monkeypatch.setattr(repository, "create", fail_on_reversal)

    with pytest.raises(RuntimeError, match="Simulated reversal failure"):
        finance.correct_transaction(
            original.id,
            replacement,
            reason="Rollback test",
            correction_date=date(2027, 1, 12),
        )

    assert service.get_paid_amount(occurrence.id) == Money.from_major("4000.00", "INR")
    assert repository.get_reversal_for(original.id) is None
    assert repository.get_correction_for(original.id) is None


def test_one_time_expense_schedule_generates_single_occurrence(expense_service_db):
    service = expense_service_db["service"]
    schedule = service.create_schedule(
        name="Annual Insurance",
        frequency=ExpenseFrequency.ONCE,
        expected_amount=Money.from_major("15000.00", "INR"),
        category_id=expense_service_db["utilities"].id,
        paying_account_id=expense_service_db["main_bank"].id,
        start_date=date(2027, 3, 15),
    )

    occurrences = service.generate_occurrences(
        schedule.id,
        through_date=date(2027, 12, 31),
    )

    assert [item.due_date for item in occurrences] == [date(2027, 3, 15)]


def test_cancelled_expense_and_through_date_filtering(expense_service_db):
    service = expense_service_db["service"]
    schedule = expense_service_db["schedule"]

    later = service.generate_occurrences(
        schedule.id,
        from_date=date(2027, 2, 10),
        through_date=date(2027, 3, 10),
    )
    feb, mar = later

    service.set_occurrence_state(feb.id, ExpenseOccurrenceState.CANCELLED)

    assert (
        service.get_payment_status(feb.id, as_of=date(2027, 2, 15))
        == ExpensePaymentStatus.CANCELLED
    )
    assert service.get_remaining_amount(feb.id) == Money.from_major("0.00", "INR")
    with pytest.raises(ValueError, match="skipped or cancelled"):
        service.record_payment(
            feb.id,
            amount=Money.from_major("100.00", "INR"),
            payment_date=date(2027, 2, 10),
        )

    due_through_feb = service.list_outstanding_expenses(
        as_of=date(2027, 2, 15),
        through_date=date(2027, 2, 28),
    )
    assert [item.occurrence.id for item in due_through_feb] == [
        expense_service_db["occurrence"].id
    ]

    all_open = service.list_outstanding_expenses(as_of=date(2027, 3, 15))
    assert [item.occurrence.id for item in all_open] == [
        expense_service_db["occurrence"].id,
        mar.id,
    ]
