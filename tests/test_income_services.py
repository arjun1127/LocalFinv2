import sqlite3
from datetime import date

import pytest

from localfin.core.models.account import Account, AccountType
from localfin.core.models.category import Category, CategoryType
from localfin.core.models.income import (
    IncomeFrequency,
    IncomePaymentStatus,
    IncomeSourceType,
)
from localfin.core.models.transaction import Transaction, TransactionType
from localfin.core.money import Money
from localfin.core.services.finance_service import FinanceService
from localfin.core.services.income_service import IncomeService
from localfin.db.migrations import run_migrations
from localfin.db.repositories.accounts import AccountRepository
from localfin.db.repositories.categories import CategoryRepository


@pytest.fixture
def income_service_db():
    connection = sqlite3.connect(":memory:")
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")

    run_migrations(connection)

    account = Account("Main Bank", AccountType.BANK)
    category = Category("Salary", CategoryType.INCOME)

    AccountRepository(connection).create(account)
    CategoryRepository(connection).create(category)

    service = IncomeService(connection)

    source = service.create_source(
        name="Example Employer",
        source_type=IncomeSourceType.EMPLOYMENT,
    )

    schedule = service.create_schedule(
        income_source_id=source.id,
        name="Monthly Salary",
        frequency=IncomeFrequency.MONTHLY,
        expected_amount=Money.from_major("50000", "INR"),
        category_id=category.id,
        receiving_account_id=account.id,
        start_date=date(2027, 1, 31),
    )

    occurrences = service.generate_occurrences(
        schedule.id,
        through_date=date(2027, 1, 31),
    )

    occurrence = occurrences[0]

    yield {
        "connection": connection,
        "service": service,
        "finance": FinanceService(connection),
        "account": account,
        "category": category,
        "source": source,
        "schedule": schedule,
        "occurrence": occurrence,
    }

    connection.close()


def record_payment(db, amount="50000"):
    return db["service"].record_payment(
        db["occurrence"].id,
        amount=Money.from_major(amount, "INR"),
        payment_date=date(2027, 1, 31),
    )


def test_payment_status_is_upcoming_before_due_date(income_service_db):
    db = income_service_db

    status = db["service"].get_payment_status(
        db["occurrence"].id,
        as_of=date(2027, 1, 30),
    )

    assert status == IncomePaymentStatus.UPCOMING


def test_payment_status_is_due_on_due_date(income_service_db):
    db = income_service_db

    status = db["service"].get_payment_status(
        db["occurrence"].id,
        as_of=date(2027, 1, 31),
    )

    assert status == IncomePaymentStatus.DUE


def test_payment_status_is_overdue_after_due_date(income_service_db):
    db = income_service_db

    status = db["service"].get_payment_status(
        db["occurrence"].id,
        as_of=date(2027, 2, 1),
    )

    assert status == IncomePaymentStatus.OVERDUE


def test_record_payment_creates_income_transaction(income_service_db):
    db = income_service_db

    transaction = record_payment(db)

    assert transaction.transaction_type == TransactionType.INCOME
    assert transaction.amount == 5_000_000
    assert transaction.currency == "INR"
    assert transaction.account_id == db["account"].id
    assert transaction.category_id == db["category"].id
    assert transaction.income_source_id == db["source"].id
    assert transaction.income_occurrence_id == db["occurrence"].id


def test_record_payment_uses_default_description(income_service_db):
    db = income_service_db

    transaction = record_payment(db)

    assert transaction.description == "Income payment: Monthly Salary"


def test_record_payment_uses_custom_description(income_service_db):
    db = income_service_db

    transaction = db["service"].record_payment(
        db["occurrence"].id,
        amount=Money.from_major("50000", "INR"),
        payment_date=date(2027, 1, 31),
        description="January salary received",
    )

    assert transaction.description == "January salary received"


def test_payment_status_becomes_received(income_service_db):
    db = income_service_db
    record_payment(db)

    status = db["service"].get_payment_status(
        db["occurrence"].id,
        as_of=date(2027, 1, 31),
    )

    assert status == IncomePaymentStatus.RECEIVED


def test_partial_payment_is_detected(income_service_db):
    db = income_service_db
    record_payment(db, amount="25000")

    status = db["service"].get_payment_status(
        db["occurrence"].id,
        as_of=date(2027, 1, 31),
    )

    assert status == IncomePaymentStatus.PARTIALLY_RECEIVED


def test_payment_above_expected_amount_is_received(income_service_db):
    db = income_service_db
    record_payment(db, amount="55000")

    status = db["service"].get_payment_status(
        db["occurrence"].id,
        as_of=date(2027, 1, 31),
    )

    assert status == IncomePaymentStatus.RECEIVED


def test_duplicate_active_payment_is_rejected(income_service_db):
    db = income_service_db
    record_payment(db)

    with pytest.raises(ValueError, match="already has an active payment"):
        record_payment(db)


@pytest.mark.parametrize("amount", ["0", "-100"])
def test_non_positive_payment_is_rejected(income_service_db, amount):
    db = income_service_db

    with pytest.raises(ValueError):
        db["service"].record_payment(
            db["occurrence"].id,
            amount=Money.from_major(amount, "INR"),
            payment_date=date(2027, 1, 31),
        )


def test_payment_currency_must_match_occurrence(income_service_db):
    db = income_service_db

    with pytest.raises(ValueError, match="currency must match"):
        db["service"].record_payment(
            db["occurrence"].id,
            amount=Money.from_major("100", "USD"),
            payment_date=date(2027, 1, 31),
        )


def test_reversing_payment_allows_recording_again(income_service_db):
    db = income_service_db

    original = record_payment(db)

    db["finance"].reverse_transaction(
        original.id,
        reason="Incorrect payment entry",
        reversal_date=date(2027, 2, 1),
    )

    replacement = record_payment(db, amount="48000")

    assert replacement.id != original.id

    status = db["service"].get_payment_status(
        db["occurrence"].id,
        as_of=date(2027, 2, 1),
    )

    assert status == IncomePaymentStatus.PARTIALLY_RECEIVED


def test_corrected_payment_is_the_effective_payment(income_service_db):
    db = income_service_db

    original = record_payment(db, amount="45000")

    replacement = Transaction(
        account_id=db["account"].id,
        category_id=db["category"].id,
        transaction_type=TransactionType.INCOME,
        amount=5_000_000,
        currency="INR",
        transaction_date=date(2027, 1, 31),
        description="Corrected January salary",
    )

    reversal, corrected = db["finance"].correct_transaction(
        original.id,
        replacement,
        reason="Corrected salary amount",
        correction_date=date(2027, 2, 1),
    )

    assert reversal.reversal_of_id == original.id
    assert corrected.corrects_transaction_id == original.id
    assert corrected.income_source_id == db["source"].id
    assert corrected.income_occurrence_id == db["occurrence"].id

    status = db["service"].get_payment_status(
        db["occurrence"].id,
        as_of=date(2027, 2, 1),
    )

    assert status == IncomePaymentStatus.RECEIVED
