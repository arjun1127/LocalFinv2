from datetime import UTC, date, datetime
from typing import Any

import pytest

from localfin.core.models.debt import (
    Debt,
    DebtInstalment,
    DebtInstalmentState,
    DebtInstalmentStatus,
    DebtRateChange,
    DebtStatus,
    DebtType,
    InterestType,
)
from localfin.core.models.transaction import Transaction, TransactionType


def make_debt(**overrides):
    values = {
        "name": "Personal Loan",
        "lender": "HDFC Bank",
        "debt_type": DebtType.PERSONAL_LOAN,
        "original_principal": 10_000_000,
        "currency": "INR",
        "interest_type": InterestType.FIXED,
        "annual_interest_rate_bps": 1050,
        "start_date": date(2027, 1, 1),
    }
    values.update(overrides)
    return Debt(**values)


def test_create_debt_variants():
    personal = make_debt()
    assert personal.status == DebtStatus.ACTIVE
    assert personal.annual_interest_rate_bps == 1050
    assert personal.opening_balance == 0
    assert personal.id
    assert personal.created_at is not None and personal.created_at.tzinfo is not None

    friend = make_debt(
        name="Friend Loan",
        lender="Rohan",
        debt_type=DebtType.INFORMAL,
        original_principal=500_000,
        interest_type=InterestType.NONE,
        annual_interest_rate_bps=0,
    )
    assert friend.interest_type == InterestType.NONE
    assert friend.id != personal.id


def test_debt_validation_rules():
    with pytest.raises(ValueError, match="name"):
        make_debt(name="   ")

    with pytest.raises(ValueError, match="Lender"):
        make_debt(lender="  ")

    with pytest.raises(ValueError, match="greater than zero"):
        make_debt(original_principal=0)

    with pytest.raises(TypeError, match="integer"):
        make_debt(original_principal=1000.5)

    with pytest.raises(ValueError, match="Unsupported currency"):
        make_debt(currency="XYZ")

    with pytest.raises(ValueError, match="Interest-free"):
        make_debt(interest_type=InterestType.NONE, annual_interest_rate_bps=500)

    with pytest.raises(ValueError, match="between 0 and"):
        make_debt(annual_interest_rate_bps=100_001)

    with pytest.raises(ValueError, match="cannot exceed"):
        make_debt(opening_balance=10_000_001)

    with pytest.raises(ValueError, match="cannot be negative"):
        make_debt(opening_balance=-1)

    with pytest.raises(ValueError, match="maturity_date"):
        make_debt(start_date=date(2027, 5, 1), maturity_date=date(2027, 4, 1))

    with pytest.raises(TypeError, match="date"):
        make_debt(start_date=datetime(2027, 1, 1, tzinfo=UTC))


def test_debt_and_instalment_are_immutable():
    debt = make_debt()
    target_debt: Any = debt
    with pytest.raises(AttributeError):
        target_debt.original_principal = 1

    instalment = DebtInstalment(
        debt_id=debt.id,
        due_date=date(2027, 2, 1),
        currency="INR",
        principal_due=1_000_000,
    )
    target_inst: Any = instalment
    with pytest.raises(AttributeError):
        target_inst.principal_due = 0


def test_rate_change_validation():
    entry = DebtRateChange(
        debt_id="debt-1",
        effective_date=date(2027, 6, 1),
        annual_interest_rate_bps=925,
        notes="Repo rate cut",
    )
    assert entry.annual_interest_rate_bps == 925

    with pytest.raises(ValueError, match="between 0 and"):
        DebtRateChange(
            debt_id="debt-1",
            effective_date=date(2027, 6, 1),
            annual_interest_rate_bps=-10,
        )


def test_debt_instalment_validation_and_status_lifecycle():
    with pytest.raises(ValueError, match="greater than zero"):
        DebtInstalment(
            debt_id="debt-1",
            due_date=date(2027, 2, 1),
            currency="INR",
            principal_due=0,
            interest_due=0,
        )

    instalment = DebtInstalment(
        debt_id="debt-1",
        due_date=date(2027, 2, 1),
        currency="INR",
        principal_due=1_000_000,
        interest_due=100_000,
    )
    assert instalment.total_due == 1_100_000

    assert (
        instalment.payment_status(0, 0, as_of=date(2027, 1, 20))
        == DebtInstalmentStatus.UPCOMING
    )
    assert (
        instalment.payment_status(0, 0, as_of=date(2027, 2, 1))
        == DebtInstalmentStatus.DUE
    )
    assert (
        instalment.payment_status(0, 0, as_of=date(2027, 2, 2))
        == DebtInstalmentStatus.OVERDUE
    )
    assert (
        instalment.payment_status(500_000, 0, as_of=date(2027, 2, 2))
        == DebtInstalmentStatus.PARTIALLY_PAID
    )
    assert (
        instalment.payment_status(1_000_000, 0, as_of=date(2027, 2, 2))
        == DebtInstalmentStatus.PARTIALLY_PAID
    )
    assert (
        instalment.payment_status(1_000_000, 100_000, as_of=date(2027, 2, 2))
        == DebtInstalmentStatus.PAID
    )

    waived = DebtInstalment(
        debt_id="debt-1",
        due_date=date(2027, 2, 1),
        currency="INR",
        principal_due=1_000_000,
        state=DebtInstalmentState.WAIVED,
    )
    assert (
        waived.payment_status(0, 0, as_of=date(2027, 3, 1))
        == DebtInstalmentStatus.WAIVED
    )

    cancelled = DebtInstalment(
        debt_id="debt-1",
        due_date=date(2027, 2, 1),
        currency="INR",
        principal_due=1_000_000,
        state=DebtInstalmentState.CANCELLED,
    )
    assert (
        cancelled.payment_status(0, 0, as_of=date(2027, 3, 1))
        == DebtInstalmentStatus.CANCELLED
    )


def test_transaction_debt_field_validations():
    # Loan proceeds require debt_id, reject category_id and debt_instalment_id
    with pytest.raises(ValueError, match="require a debt_id"):
        Transaction(
            account_id="acc-1",
            transaction_type=TransactionType.LOAN_PROCEEDS,
            amount=10000,
            currency="INR",
            transaction_date=date(2027, 1, 1),
        )

    with pytest.raises(ValueError, match="cannot have a category"):
        Transaction(
            account_id="acc-1",
            category_id="cat-1",
            transaction_type=TransactionType.LOAN_PROCEEDS,
            amount=10000,
            currency="INR",
            transaction_date=date(2027, 1, 1),
            debt_id="debt-1",
        )

    with pytest.raises(ValueError, match="cannot reference a debt instalment"):
        Transaction(
            account_id="acc-1",
            transaction_type=TransactionType.LOAN_PROCEEDS,
            amount=10000,
            currency="INR",
            transaction_date=date(2027, 1, 1),
            debt_id="debt-1",
            debt_instalment_id="inst-1",
        )

    # Principal repayment requires debt_id and rejects category_id
    with pytest.raises(ValueError, match="require a debt_id"):
        Transaction(
            account_id="acc-1",
            transaction_type=TransactionType.DEBT_PRINCIPAL_REPAYMENT,
            amount=10000,
            currency="INR",
            transaction_date=date(2027, 1, 1),
        )

    with pytest.raises(ValueError, match="cannot have a category"):
        Transaction(
            account_id="acc-1",
            category_id="cat-1",
            transaction_type=TransactionType.DEBT_PRINCIPAL_REPAYMENT,
            amount=10000,
            currency="INR",
            transaction_date=date(2027, 1, 1),
            debt_id="debt-1",
        )

    # Income and transfer cannot reference debt
    with pytest.raises(ValueError, match="cannot reference debt"):
        Transaction(
            account_id="acc-1",
            transaction_type=TransactionType.INCOME,
            amount=10000,
            currency="INR",
            transaction_date=date(2027, 1, 1),
            debt_id="debt-1",
        )

    with pytest.raises(ValueError, match="cannot reference debt"):
        Transaction(
            account_id="acc-1",
            destination_account_id="acc-2",
            transaction_type=TransactionType.TRANSFER,
            amount=10000,
            currency="INR",
            transaction_date=date(2027, 1, 1),
            debt_id="debt-1",
        )

    # Expense cannot link to both expense_occurrence_id and debt_id
    with pytest.raises(ValueError, match="both an expense occurrence and a debt"):
        Transaction(
            account_id="acc-1",
            category_id="cat-1",
            transaction_type=TransactionType.EXPENSE,
            amount=10000,
            currency="INR",
            transaction_date=date(2027, 1, 1),
            expense_occurrence_id="occ-1",
            debt_id="debt-1",
        )

    # Instalment requires debt_id
    with pytest.raises(ValueError, match="requires a debt_id"):
        Transaction(
            account_id="acc-1",
            category_id="cat-1",
            transaction_type=TransactionType.EXPENSE,
            amount=10000,
            currency="INR",
            transaction_date=date(2027, 1, 1),
            debt_instalment_id="inst-1",
        )
