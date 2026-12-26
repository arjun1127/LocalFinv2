import sqlite3
from dataclasses import replace
from datetime import date

import pytest

from localfin.core.models.account import Account, AccountType
from localfin.core.models.category import Category, CategoryType
from localfin.core.models.debt import (
    Debt,
    DebtInstalment,
    DebtInstalmentState,
    DebtRateChange,
    DebtStatus,
    DebtType,
    InterestType,
)
from localfin.core.models.transaction import Transaction, TransactionType
from localfin.db.migrations import run_migrations
from localfin.db.repositories.accounts import AccountRepository
from localfin.db.repositories.categories import CategoryRepository
from localfin.db.repositories.debt import (
    DebtInstalmentRepository,
    DebtRateHistoryRepository,
    DebtRepository,
)
from localfin.db.repositories.errors import RecordNotFoundError
from localfin.db.repositories.transactions import TransactionRepository


@pytest.fixture
def debt_repo_db():
    connection = sqlite3.connect(":memory:")
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    run_migrations(connection)

    account = Account("Main Bank", AccountType.BANK, currency="INR", opening_balance=0)
    interest_cat = Category("Loan Interest", CategoryType.EXPENSE)
    AccountRepository(connection).create(account)
    CategoryRepository(connection).create(interest_cat)

    yield {
        "connection": connection,
        "account": account,
        "interest_cat": interest_cat,
        "accounts": AccountRepository(connection),
        "categories": CategoryRepository(connection),
        "debts": DebtRepository(connection),
        "rates": DebtRateHistoryRepository(connection),
        "instalments": DebtInstalmentRepository(connection),
        "transactions": TransactionRepository(connection),
    }
    connection.close()


def make_debt(db, **overrides):
    values = {
        "name": "Personal Loan",
        "lender": "HDFC Bank",
        "debt_type": DebtType.PERSONAL_LOAN,
        "original_principal": 10_000_000,
        "currency": "INR",
        "interest_type": InterestType.VARIABLE,
        "annual_interest_rate_bps": 950,
        "start_date": date(2027, 1, 1),
        "default_account_id": db["account"].id,
        "interest_category_id": db["interest_cat"].id,
    }
    values.update(overrides)
    return Debt(**values)


def test_debt_repository_crud_and_filters(debt_repo_db):
    repo = debt_repo_db["debts"]
    loan = make_debt(debt_repo_db)
    friend = make_debt(
        debt_repo_db,
        name="Friend Loan",
        lender="Alice",
        debt_type=DebtType.INFORMAL,
        interest_type=InterestType.NONE,
        annual_interest_rate_bps=0,
        status=DebtStatus.CLOSED,
    )
    repo.create(loan)
    repo.create(friend)

    assert repo.get_by_id(loan.id) == loan
    assert repo.get_by_id("missing") is None
    assert [d.id for d in repo.list_all(status=DebtStatus.ACTIVE)] == [loan.id]
    assert [d.id for d in repo.list_all(debt_type=DebtType.INFORMAL)] == [friend.id]
    assert len(repo.list_all(currency="INR")) == 2

    updated = repo.update(replace(loan, notes="Refinanced terms"))
    assert updated.notes == "Refinanced terms"
    assert updated.created_at == loan.created_at

    with pytest.raises(RecordNotFoundError):
        repo.update(make_debt(debt_repo_db, name="Missing"))


def test_debt_terms_locked_and_account_category_guards(debt_repo_db):
    debt = make_debt(debt_repo_db)
    debt_repo_db["debts"].create(debt)

    # Account currency and category type guarded by repository even before transactions
    with pytest.raises(ValueError, match="debts"):
        debt_repo_db["accounts"].update(
            replace(debt_repo_db["account"], currency="JPY")
        )
    with pytest.raises(ValueError, match="debts"):
        debt_repo_db["categories"].update(
            replace(debt_repo_db["interest_cat"], category_type=CategoryType.INCOME)
        )

    instalment = DebtInstalment(
        debt_id=debt.id,
        due_date=date(2027, 2, 1),
        currency="INR",
        principal_due=1_000_000,
        interest_due=100_000,
    )
    debt_repo_db["instalments"].create(instalment)

    with pytest.raises(ValueError, match="after instalments or transactions"):
        debt_repo_db["debts"].update(replace(debt, original_principal=20_000_000))


def test_rate_history_repository_queries(debt_repo_db):
    debt = make_debt(debt_repo_db)
    debt_repo_db["debts"].create(debt)
    rates = debt_repo_db["rates"]

    r1 = DebtRateChange(
        debt_id=debt.id,
        effective_date=date(2027, 1, 1),
        annual_interest_rate_bps=950,
    )
    r2 = DebtRateChange(
        debt_id=debt.id,
        effective_date=date(2027, 7, 1),
        annual_interest_rate_bps=1025,
    )
    rates.record(r1)
    rates.record(r2)

    assert rates.list_for_debt(debt.id) == [r1, r2]
    assert rates.get_rate_as_of(debt.id, as_of=date(2027, 3, 1)) == r1
    assert rates.get_rate_as_of(debt.id, as_of=date(2027, 7, 1)) == r2
    assert rates.get_rate_as_of(debt.id, as_of=date(2026, 12, 31)) is None


def test_instalment_repository_state_guard_after_payment(debt_repo_db):
    debt = make_debt(debt_repo_db)
    debt_repo_db["debts"].create(debt)
    instalment = DebtInstalment(
        debt_id=debt.id,
        due_date=date(2027, 2, 1),
        currency="INR",
        principal_due=1_000_000,
        interest_due=100_000,
    )
    repo = debt_repo_db["instalments"]
    repo.create(instalment)

    waived = repo.set_state(instalment.id, DebtInstalmentState.WAIVED)
    assert waived.state == DebtInstalmentState.WAIVED
    reopened = repo.set_state(instalment.id, DebtInstalmentState.OPEN)
    assert reopened.state == DebtInstalmentState.OPEN

    debt_repo_db["transactions"].create(
        Transaction(
            account_id=debt_repo_db["account"].id,
            transaction_type=TransactionType.DEBT_PRINCIPAL_REPAYMENT,
            amount=500_000,
            currency="INR",
            transaction_date=date(2027, 2, 1),
            debt_id=debt.id,
            debt_instalment_id=instalment.id,
        )
    )

    with pytest.raises(ValueError, match="linked"):
        repo.set_state(instalment.id, DebtInstalmentState.CANCELLED)
