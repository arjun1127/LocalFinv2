from datetime import UTC, date, datetime
from typing import Any

import pytest

from localfin.core.models.transaction import Transaction, TransactionType


def make_transaction(**overrides):
    values = {
        "account_id": "account-001",
        "transaction_type": TransactionType.EXPENSE,
        "amount": 15000,
        "currency": "INR",
        "transaction_date": date(2026, 12, 17),
        "category_id": "category-001",
        "description": "Groceries",
    }
    values.update(overrides)
    return Transaction(**values)


def test_create_expense_transaction():
    transaction = make_transaction()

    assert transaction.transaction_type == TransactionType.EXPENSE
    assert transaction.amount == 15000
    assert transaction.currency == "INR"
    assert transaction.category_id == "category-001"


def test_create_income_transaction():
    transaction = make_transaction(
        transaction_type=TransactionType.INCOME,
        category_id="category-income-001",
    )

    assert transaction.transaction_type == TransactionType.INCOME


def test_create_transfer_transaction():
    transaction = make_transaction(
        transaction_type=TransactionType.TRANSFER,
        category_id=None,
        destination_account_id="account-002",
    )

    assert transaction.account_id == "account-001"
    assert transaction.destination_account_id == "account-002"


def test_transfer_requires_destination_account():
    with pytest.raises(ValueError):
        make_transaction(
            transaction_type=TransactionType.TRANSFER,
            category_id=None,
        )


def test_transfer_cannot_have_category():
    with pytest.raises(ValueError):
        make_transaction(
            transaction_type=TransactionType.TRANSFER,
            destination_account_id="account-002",
        )


def test_transfer_cannot_target_same_account():
    with pytest.raises(ValueError):
        make_transaction(
            transaction_type=TransactionType.TRANSFER,
            category_id=None,
            destination_account_id="account-001",
        )


def test_non_transfer_cannot_have_destination():
    with pytest.raises(ValueError):
        make_transaction(destination_account_id="account-002")


def test_zero_amount_rejected():
    with pytest.raises(ValueError):
        make_transaction(amount=0)


def test_negative_amount_rejected():
    with pytest.raises(ValueError):
        make_transaction(amount=-100)


def test_float_amount_rejected():
    with pytest.raises(TypeError):
        make_transaction(amount=100.50)


def test_boolean_amount_rejected():
    with pytest.raises(TypeError):
        make_transaction(amount=True)


def test_invalid_currency_rejected():
    with pytest.raises(ValueError):
        make_transaction(currency="XYZ")


def test_empty_account_id_rejected():
    with pytest.raises(ValueError):
        make_transaction(account_id=" ")


def test_datetime_rejected_as_transaction_date():
    with pytest.raises(TypeError):
        make_transaction(transaction_date=datetime(2026, 12, 17, tzinfo=UTC))


def test_transaction_gets_unique_id():
    first = make_transaction()
    second = make_transaction()

    assert first.id != second.id


def test_transaction_gets_timezone_aware_timestamp():
    transaction = make_transaction()

    assert transaction.created_at is not None
    assert transaction.created_at.tzinfo is not None


def test_transaction_is_immutable():
    transaction = make_transaction()
    target: Any = transaction

    with pytest.raises(AttributeError):
        target.amount = 20000


def test_transaction_cannot_reverse_or_correct_itself():
    with pytest.raises(ValueError, match="reverse itself"):
        make_transaction(id="tx-1", reversal_of_id="tx-1")

    with pytest.raises(ValueError, match="correct itself"):
        make_transaction(id="tx-2", corrects_transaction_id="tx-2")


def test_transaction_cannot_be_both_reversal_and_correction():
    with pytest.raises(ValueError, match="both a reversal and a correction"):
        make_transaction(
            reversal_of_id="tx-1",
            corrects_transaction_id="tx-2",
        )


def test_income_occurrence_requires_income_source():
    with pytest.raises(ValueError, match="requires an income source"):
        make_transaction(
            transaction_type=TransactionType.INCOME,
            income_occurrence_id="occurrence-001",
        )


def test_only_income_transactions_can_reference_income_records():
    with pytest.raises(ValueError, match="Only income transactions"):
        make_transaction(
            transaction_type=TransactionType.EXPENSE,
            income_source_id="source-001",
        )

    with pytest.raises(ValueError, match="Only income transactions"):
        make_transaction(
            transaction_type=TransactionType.TRANSFER,
            category_id=None,
            destination_account_id="account-002",
            income_source_id="source-001",
            income_occurrence_id="occurrence-001",
        )


def test_empty_income_references_rejected():
    with pytest.raises(ValueError, match="income_source_id"):
        make_transaction(
            transaction_type=TransactionType.INCOME,
            income_source_id="   ",
        )

    with pytest.raises(ValueError, match="income_occurrence_id"):
        make_transaction(
            transaction_type=TransactionType.INCOME,
            income_source_id="source-001",
            income_occurrence_id="   ",
        )


def test_only_expense_transactions_can_reference_expense_occurrence():
    with pytest.raises(ValueError, match="Only expense transactions"):
        make_transaction(
            transaction_type=TransactionType.INCOME,
            expense_occurrence_id="expense-occurrence-001",
        )

    with pytest.raises(ValueError, match="Only expense transactions"):
        make_transaction(
            transaction_type=TransactionType.TRANSFER,
            category_id=None,
            destination_account_id="account-002",
            expense_occurrence_id="expense-occurrence-001",
        )


def test_empty_expense_occurrence_id_rejected():
    with pytest.raises(ValueError, match="expense_occurrence_id"):
        make_transaction(
            transaction_type=TransactionType.EXPENSE,
            expense_occurrence_id="   ",
        )
