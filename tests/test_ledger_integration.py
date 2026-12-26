import json
import sqlite3
from dataclasses import replace
from datetime import date

import pytest

from localfin.core.models.account import Account, AccountType
from localfin.core.models.category import Category, CategoryType
from localfin.core.models.expense import ExpenseFrequency, ExpensePaymentStatus
from localfin.core.models.income import (
    IncomeFrequency,
    IncomePaymentStatus,
    IncomeSourceType,
)
from localfin.core.models.transaction import Transaction, TransactionType
from localfin.core.money import Money
from localfin.core.services.balance_service import BalanceService
from localfin.core.services.expense_service import ExpenseService
from localfin.core.services.finance_service import FinanceService
from localfin.core.services.income_service import IncomeService
from localfin.db.migrations import run_migrations
from localfin.db.repositories.accounts import AccountRepository
from localfin.db.repositories.categories import CategoryRepository
from localfin.db.repositories.transactions import TransactionRepository


def test_full_ledger_integration_income_expense_transfer_audit():
    connection = sqlite3.connect(":memory:")
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")

    try:
        run_migrations(connection)

        accounts = AccountRepository(connection)
        categories = CategoryRepository(connection)
        transactions = TransactionRepository(connection)
        finance = FinanceService(connection)
        balances = BalanceService(connection)
        income_service = IncomeService(connection)
        expense_service = ExpenseService(connection)

        bank = Account(
            "Main Bank",
            AccountType.BANK,
            currency="INR",
            opening_balance=1000000,
        )
        savings = Account(
            "Savings",
            AccountType.BANK,
            currency="INR",
            opening_balance=500000,
        )
        salary_cat = Category("Salary", CategoryType.INCOME)
        rent_cat = Category("Rent", CategoryType.EXPENSE)

        accounts.create(bank)
        accounts.create(savings)
        categories.create(salary_cat)
        categories.create(rent_cat)

        employer = income_service.create_source(
            name="Acme Corp",
            source_type=IncomeSourceType.EMPLOYMENT,
        )
        salary_schedule = income_service.create_schedule(
            income_source_id=employer.id,
            name="Monthly Salary",
            frequency=IncomeFrequency.MONTHLY,
            expected_amount=Money.from_major("50000.00", "INR"),
            category_id=salary_cat.id,
            receiving_account_id=bank.id,
            start_date=date(2027, 1, 1),
        )
        salary_occ = income_service.generate_occurrences(
            salary_schedule.id,
            through_date=date(2027, 1, 1),
        )[0]

        rent_schedule = expense_service.create_schedule(
            name="Apartment Rent",
            frequency=ExpenseFrequency.MONTHLY,
            expected_amount=Money.from_major("20000.00", "INR"),
            category_id=rent_cat.id,
            paying_account_id=bank.id,
            start_date=date(2027, 1, 5),
        )
        rent_occ = expense_service.generate_occurrences(
            rent_schedule.id,
            through_date=date(2027, 1, 5),
        )[0]

        # Record salary initially at wrong amount, then correct it.
        salary_tx = income_service.record_payment(
            salary_occ.id,
            amount=Money.from_major("45000.00", "INR"),
            payment_date=date(2027, 1, 1),
        )
        finance.correct_transaction(
            salary_tx.id,
            Transaction(
                account_id=bank.id,
                category_id=salary_cat.id,
                transaction_type=TransactionType.INCOME,
                amount=5000000,
                currency="INR",
                transaction_date=date(2027, 1, 1),
                description="Corrected full salary",
            ),
            reason="Adjusted to full net pay",
            correction_date=date(2027, 1, 2),
        )

        # Pay rent in two installments, reverse a duplicate, then finish paying.
        rent_part1 = expense_service.record_payment(
            rent_occ.id,
            amount=Money.from_major("12000.00", "INR"),
            payment_date=date(2027, 1, 5),
        )
        rent_dup = expense_service.record_payment(
            rent_occ.id,
            amount=Money.from_major("12000.00", "INR"),
            payment_date=date(2027, 1, 5),
        )
        finance.reverse_transaction(
            rent_dup.id,
            reason="Duplicate bank transfer",
            reversal_date=date(2027, 1, 6),
        )
        expense_service.record_payment(
            rent_occ.id,
            amount=Money.from_major("8000.00", "INR"),
            payment_date=date(2027, 1, 7),
        )

        # Transfer ₹10,000 to savings.
        finance.transfer_funds(
            source_account_id=bank.id,
            destination_account_id=savings.id,
            amount=Money.from_major("10000.00", "INR"),
            transaction_date=date(2027, 1, 8),
            description="Monthly savings",
        )

        # Main Bank: 10,000 + 50,000 - 20,000 - 10,000 = 30,000
        # Savings:    5,000 + 10,000 = 15,000
        assert balances.get_balance(bank.id).balance == Money.from_major(
            "30000.00", "INR"
        )
        assert balances.get_balance(savings.id).balance == Money.from_major(
            "15000.00", "INR"
        )

        assert (
            income_service.get_payment_status(salary_occ.id, as_of=date(2027, 1, 10))
            == IncomePaymentStatus.RECEIVED
        )
        assert (
            expense_service.get_payment_status(rent_occ.id, as_of=date(2027, 1, 10))
            == ExpensePaymentStatus.PAID
        )
        assert expense_service.get_outstanding_totals(as_of=date(2027, 1, 10)) == {}

        # Audit snapshots preserve both income and expense linkage.
        salary_audit = transactions.get_audit_history(salary_tx.id)
        assert [row["event_type"] for row in salary_audit] == [
            "created",
            "corrected",
            "reversed",
        ]
        salary_snapshot = json.loads(salary_audit[0]["snapshot_json"])
        assert salary_snapshot["income_source_id"] == employer.id
        assert salary_snapshot["income_occurrence_id"] == salary_occ.id
        assert salary_snapshot["expense_occurrence_id"] is None

        rent_audit = transactions.get_audit_history(rent_part1.id)
        assert [row["event_type"] for row in rent_audit] == ["created"]
        rent_snapshot = json.loads(rent_audit[0]["snapshot_json"])
        assert rent_snapshot["expense_occurrence_id"] == rent_occ.id
        assert rent_snapshot["income_occurrence_id"] is None

        dup_audit = transactions.get_audit_history(rent_dup.id)
        assert [row["event_type"] for row in dup_audit] == ["created", "reversed"]
        assert json.loads(dup_audit[1]["snapshot_json"])["expense_occurrence_id"] == (
            rent_occ.id
        )

        # Repository-level locks prevent changing currency/category type while
        # schedules reference them (even without checking transactions directly).
        unused_bank = Account("Bill Bank", AccountType.BANK, currency="INR")
        unused_cat = Category("Subscriptions", CategoryType.EXPENSE)
        accounts.create(unused_bank)
        categories.create(unused_cat)
        expense_service.create_schedule(
            name="Cloud Backup",
            frequency=ExpenseFrequency.MONTHLY,
            expected_amount=Money.from_major("500.00", "INR"),
            category_id=unused_cat.id,
            paying_account_id=unused_bank.id,
            start_date=date(2027, 2, 1),
        )
        with pytest.raises(ValueError, match="schedules or debts reference"):
            accounts.update(replace(unused_bank, currency="JPY"))
        with pytest.raises(ValueError, match="schedules or debts reference"):
            categories.update(replace(unused_cat, category_type=CategoryType.INCOME))

        # Only the single transactions ledger stores actual payments.
        tables = {
            row["name"]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            )
        }
        assert "transactions" in tables
        assert "expense_transactions" not in tables
        assert "expense_payments" not in tables
    finally:
        connection.close()
