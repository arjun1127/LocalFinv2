from typing import Any

import pytest

from localfin.core.models.account import Account, AccountType


def test_create_bank_account():
    account = Account(
        name="Main Bank",
        account_type=AccountType.BANK,
        currency="INR",
        opening_balance=100000,
    )

    assert account.name == "Main Bank"
    assert account.account_type == AccountType.BANK
    assert account.opening_balance == 100000


def test_account_gets_unique_id():
    first = Account("Savings", AccountType.BANK)
    second = Account("Wallet", AccountType.WALLET)

    assert first.id != second.id


def test_account_gets_creation_timestamp():
    account = Account("Cash", AccountType.CASH)

    assert account.created_at is not None
    assert account.created_at.tzinfo is not None


def test_empty_account_name_rejected():
    with pytest.raises(ValueError):
        Account("   ", AccountType.BANK)


def test_invalid_account_type_rejected():
    invalid_type: Any = "bank"

    with pytest.raises(TypeError):
        Account("Savings", invalid_type)


def test_invalid_currency_rejected():
    with pytest.raises(ValueError):
        Account("Savings", AccountType.BANK, currency="XYZ")


def test_float_opening_balance_rejected():
    invalid_balance: Any = 100.50

    with pytest.raises(TypeError):
        Account("Savings", AccountType.BANK, opening_balance=invalid_balance)


def test_account_is_immutable():
    account = Account("Savings", AccountType.BANK)
    target: Any = account

    with pytest.raises(AttributeError):
        target.name = "Updated Savings"
