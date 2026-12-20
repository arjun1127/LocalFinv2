import sqlite3
from datetime import date

import pytest

from localfin.core.models.account import Account, AccountType
from localfin.core.models.category import Category, CategoryType
from localfin.core.models.transaction import (
    Transaction,
    TransactionType,
)
from localfin.db.migrations import run_migrations
from localfin.db.repositories.accounts import AccountRepository
from localfin.db.repositories.categories import CategoryRepository
from localfin.db.repositories.errors import RecordNotFoundError
from localfin.db.repositories.transactions import TransactionRepository


@pytest.fixture
def connection():
    db = sqlite3.connect(":memory:")
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys = ON")

    run_migrations(db)

    yield db
    db.close()


def test_account_create_and_retrieve(connection):
    repository = AccountRepository(connection)

    account = Account(
        name="Main Savings",
        account_type=AccountType.BANK,
        currency="INR",
        opening_balance=100000,
    )

    repository.create(account)
    retrieved = repository.get_by_id(account.id)

    assert retrieved == account


def test_account_get_missing_returns_none(connection):
    repository = AccountRepository(connection)

    assert repository.get_by_id("missing-id") is None


def test_account_list_excludes_inactive(connection):
    repository = AccountRepository(connection)

    active = Account("Savings", AccountType.BANK)
    inactive = Account(
        "Old Wallet",
        AccountType.WALLET,
        is_active=False,
    )

    repository.create(active)
    repository.create(inactive)

    accounts = repository.list_all(include_inactive=False)

    assert len(accounts) == 1
    assert accounts[0].id == active.id


def test_account_list_includes_inactive_by_default(connection):
    repository = AccountRepository(connection)

    repository.create(Account("Savings", AccountType.BANK))
    repository.create(Account("Old Wallet", AccountType.WALLET, is_active=False))

    assert len(repository.list_all()) == 2


def test_account_update(connection):
    repository = AccountRepository(connection)

    account = Account("Savings", AccountType.BANK)
    repository.create(account)

    updated = Account(
        id=account.id,
        name="Updated Savings",
        account_type=AccountType.BANK,
        currency="INR",
        opening_balance=50000,
        is_active=False,
        created_at=account.created_at,
    )

    repository.update(updated)

    retrieved = repository.get_by_id(account.id)

    assert retrieved == updated


def test_account_update_missing_raises(connection):
    repository = AccountRepository(connection)

    account = Account("Missing", AccountType.BANK)

    with pytest.raises(RecordNotFoundError):
        repository.update(account)


def test_category_create_and_retrieve(connection):
    repository = CategoryRepository(connection)

    category = Category("Salary", CategoryType.INCOME)
    repository.create(category)

    assert repository.get_by_id(category.id) == category


def test_category_get_missing_returns_none(connection):
    repository = CategoryRepository(connection)

    assert repository.get_by_id("missing-id") is None


def test_category_filter_by_type(connection):
    repository = CategoryRepository(connection)

    income = Category("Salary", CategoryType.INCOME)
    expense = Category("Food", CategoryType.EXPENSE)

    repository.create(income)
    repository.create(expense)

    results = repository.list_all(category_type=CategoryType.INCOME)

    assert len(results) == 1
    assert results[0].id == income.id


def test_category_filter_excludes_system_categories(connection):
    repository = CategoryRepository(connection)

    repository.create(Category("Salary", CategoryType.INCOME, is_system=True))
    repository.create(Category("Freelance", CategoryType.INCOME))

    results = repository.list_all(include_system=False)

    assert len(results) == 1
    assert results[0].name == "Freelance"


def test_category_update(connection):
    repository = CategoryRepository(connection)

    category = Category("Food", CategoryType.EXPENSE)
    repository.create(category)

    updated = Category(
        id=category.id,
        name="Groceries",
        category_type=CategoryType.EXPENSE,
        is_system=False,
    )

    repository.update(updated)

    assert repository.get_by_id(category.id) == updated


def test_category_update_missing_raises(connection):
    repository = CategoryRepository(connection)

    category = Category("Food", CategoryType.EXPENSE)

    with pytest.raises(RecordNotFoundError):
        repository.update(category)


def test_account_currency_can_change_before_transactions(connection):
    repository = AccountRepository(connection)
    account = Account("Savings", AccountType.BANK, currency="INR")
    repository.create(account)

    updated = Account(
        id=account.id,
        name="Savings",
        account_type=AccountType.BANK,
        currency="JPY",
        opening_balance=0,
        created_at=account.created_at,
    )

    repository.update(updated)

    retrieved = repository.get_by_id(account.id)
    assert retrieved is not None
    assert retrieved.currency == "JPY"


def test_account_currency_cannot_change_after_transactions(connection):
    accounts = AccountRepository(connection)
    transactions = TransactionRepository(connection)
    account = Account("Savings", AccountType.BANK, currency="INR")
    accounts.create(account)

    transactions.create(
        Transaction(
            account_id=account.id,
            transaction_type=TransactionType.EXPENSE,
            amount=10000,
            currency="INR",
            transaction_date=date(2026, 12, 18),
        )
    )

    updated = Account(
        id=account.id,
        name="Savings",
        account_type=AccountType.BANK,
        currency="JPY",
        opening_balance=0,
        created_at=account.created_at,
    )

    with pytest.raises(ValueError, match="Cannot change account currency"):
        accounts.update(updated)


def test_category_type_can_change_before_transactions(connection):
    repository = CategoryRepository(connection)
    category = Category("Misc", CategoryType.EXPENSE)
    repository.create(category)

    updated = Category(
        id=category.id,
        name="Misc",
        category_type=CategoryType.INCOME,
        is_system=False,
    )

    repository.update(updated)

    retrieved = repository.get_by_id(category.id)
    assert retrieved is not None
    assert retrieved.category_type == CategoryType.INCOME


def test_category_type_cannot_change_after_transactions(connection):
    accounts = AccountRepository(connection)
    categories = CategoryRepository(connection)
    transactions = TransactionRepository(connection)

    account = Account("Savings", AccountType.BANK, currency="INR")
    category = Category("Food", CategoryType.EXPENSE)
    accounts.create(account)
    categories.create(category)

    transactions.create(
        Transaction(
            account_id=account.id,
            category_id=category.id,
            transaction_type=TransactionType.EXPENSE,
            amount=10000,
            currency="INR",
            transaction_date=date(2026, 12, 18),
        )
    )

    updated = Category(
        id=category.id,
        name="Food",
        category_type=CategoryType.INCOME,
        is_system=False,
    )

    with pytest.raises(ValueError, match="Cannot change category type"):
        categories.update(updated)


def test_account_opening_balance_cannot_change_after_transactions(connection):
    accounts = AccountRepository(connection)
    transactions = TransactionRepository(connection)
    account = Account("Savings", AccountType.BANK)
    accounts.create(account)

    transactions.create(
        Transaction(
            account_id=account.id,
            transaction_type=TransactionType.EXPENSE,
            amount=10000,
            currency="INR",
            transaction_date=date(2026, 12, 18),
        )
    )

    updated = Account(
        id=account.id,
        name=account.name,
        account_type=account.account_type,
        currency=account.currency,
        opening_balance=50000,
        created_at=account.created_at,
    )

    with pytest.raises(ValueError, match="opening balance"):
        accounts.update(updated)


def test_database_blocks_account_balance_change(connection):
    accounts = AccountRepository(connection)
    transactions = TransactionRepository(connection)
    account = Account("Savings", AccountType.BANK)
    accounts.create(account)

    transactions.create(
        Transaction(
            account_id=account.id,
            transaction_type=TransactionType.EXPENSE,
            amount=10000,
            currency="INR",
            transaction_date=date(2026, 12, 18),
        )
    )

    with pytest.raises(sqlite3.IntegrityError, match="locked"):
        connection.execute(
            "UPDATE accounts SET opening_balance = 50000 WHERE id = ?",
            (account.id,),
        )


def test_database_blocks_account_currency_change(connection):
    accounts = AccountRepository(connection)
    transactions = TransactionRepository(connection)
    account = Account("Savings", AccountType.BANK, currency="INR")
    accounts.create(account)

    transactions.create(
        Transaction(
            account_id=account.id,
            transaction_type=TransactionType.EXPENSE,
            amount=10000,
            currency="INR",
            transaction_date=date(2026, 12, 18),
        )
    )

    with pytest.raises(sqlite3.IntegrityError, match="locked"):
        connection.execute(
            "UPDATE accounts SET currency = 'JPY' WHERE id = ?",
            (account.id,),
        )


def test_database_blocks_category_type_change(connection):
    accounts = AccountRepository(connection)
    categories = CategoryRepository(connection)
    transactions = TransactionRepository(connection)

    account = Account("Savings", AccountType.BANK)
    category = Category("Food", CategoryType.EXPENSE)
    accounts.create(account)
    categories.create(category)

    transactions.create(
        Transaction(
            account_id=account.id,
            category_id=category.id,
            transaction_type=TransactionType.EXPENSE,
            amount=10000,
            currency="INR",
            transaction_date=date(2026, 12, 18),
        )
    )

    with pytest.raises(sqlite3.IntegrityError, match="locked"):
        connection.execute(
            "UPDATE categories SET category_type = 'income' WHERE id = ?",
            (category.id,),
        )


def test_database_blocks_transaction_update(connection):
    account = Account("Main Bank", AccountType.BANK)
    AccountRepository(connection).create(account)

    transaction = Transaction(
        account_id=account.id,
        transaction_type=TransactionType.EXPENSE,
        amount=10000,
        currency="INR",
        transaction_date=date(2026, 12, 18),
    )
    TransactionRepository(connection).create(transaction)

    with pytest.raises(sqlite3.IntegrityError, match="immutable"):
        connection.execute(
            "UPDATE transactions SET amount = 20000 WHERE id = ?",
            (transaction.id,),
        )


def test_database_blocks_transaction_delete(connection):
    account = Account("Main Bank", AccountType.BANK)
    AccountRepository(connection).create(account)

    transaction = Transaction(
        account_id=account.id,
        transaction_type=TransactionType.EXPENSE,
        amount=10000,
        currency="INR",
        transaction_date=date(2026, 12, 18),
    )
    TransactionRepository(connection).create(transaction)

    with pytest.raises(sqlite3.IntegrityError, match="deleted"):
        connection.execute(
            "DELETE FROM transactions WHERE id = ?",
            (transaction.id,),
        )
