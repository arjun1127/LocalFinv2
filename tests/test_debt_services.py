import json
import sqlite3
from datetime import date

import pytest

from localfin.core.models.account import Account, AccountType
from localfin.core.models.category import Category, CategoryType
from localfin.core.models.debt import (
    DebtInstalmentState,
    DebtInstalmentStatus,
    DebtStatus,
    DebtType,
    InterestType,
)
from localfin.core.models.transaction import Transaction, TransactionType
from localfin.core.money import Money
from localfin.core.services.balance_service import BalanceService
from localfin.core.services.debt_service import DebtService
from localfin.core.services.finance_service import FinanceService
from localfin.db.migrations import run_migrations
from localfin.db.repositories.accounts import AccountRepository
from localfin.db.repositories.categories import CategoryRepository
from localfin.db.repositories.transactions import TransactionRepository


@pytest.fixture
def debt_db():
    connection = sqlite3.connect(":memory:")
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    run_migrations(connection)

    bank = Account(
        "Main Bank",
        AccountType.BANK,
        currency="INR",
        opening_balance=2_000_000,
    )
    yen_bank = Account(
        "Japan Bank",
        AccountType.BANK,
        currency="JPY",
        opening_balance=100_000,
    )
    interest_cat = Category("Loan Interest", CategoryType.EXPENSE)

    accounts = AccountRepository(connection)
    accounts.create(bank)
    accounts.create(yen_bank)
    CategoryRepository(connection).create(interest_cat)

    yield {
        "connection": connection,
        "bank": bank,
        "yen_bank": yen_bank,
        "interest_cat": interest_cat,
        "debts": DebtService(connection),
        "balances": BalanceService(connection),
        "finance": FinanceService(connection),
        "transactions": TransactionRepository(connection),
    }
    connection.close()


def test_borrow_and_split_repayment_preserve_accounting_distinction(debt_db):
    debts = debt_db["debts"]
    balances = debt_db["balances"]
    transactions = debt_db["transactions"]
    bank = debt_db["bank"]

    loan = debts.create_debt(
        name="Personal Loan",
        lender="HDFC Bank",
        debt_type=DebtType.PERSONAL_LOAN,
        original_principal=Money.from_major("100000.00", "INR"),
        interest_type=InterestType.FIXED,
        annual_interest_rate_bps=1200,
        start_date=date(2027, 1, 1),
        default_account_id=bank.id,
        interest_category_id=debt_db["interest_cat"].id,
    )

    # Borrow ₹100,000 -> Cash +₹100,000, Liability +₹100,000, NOT income
    debts.record_disbursement(
        loan.id,
        amount=Money.from_major("100000.00", "INR"),
        disbursement_date=date(2027, 1, 1),
    )
    assert balances.get_balance(bank.id).balance == Money.from_major("120000.00", "INR")
    assert debts.get_debt_balance(loan.id).outstanding_principal == Money.from_major(
        "100000.00", "INR"
    )
    assert transactions.list_all(transaction_type=TransactionType.INCOME) == []

    # Repay ₹10,000 principal + ₹1,000 interest
    result = debts.record_repayment(
        loan.id,
        payment_date=date(2027, 2, 1),
        principal=Money.from_major("10000.00", "INR"),
        interest=Money.from_major("1000.00", "INR"),
    )
    assert result.principal_transaction is not None
    assert result.interest_transaction is not None

    # Cash: 20,000 + 100,000 - 10,000 - 1,000 = 109,000
    assert balances.get_balance(bank.id).balance == Money.from_major("109000.00", "INR")

    summary = debts.get_debt_balance(loan.id)
    assert summary.disbursed_principal == Money.from_major("100000.00", "INR")
    assert summary.principal_repaid == Money.from_major("10000.00", "INR")
    assert summary.interest_paid == Money.from_major("1000.00", "INR")
    assert summary.outstanding_principal == Money.from_major("90000.00", "INR")

    # Only the ₹1,000 interest counts as an expense; principal repayment does not
    expenses = transactions.list_all(transaction_type=TransactionType.EXPENSE)
    assert len(expenses) == 1
    assert expenses[0].amount == 100_000


def test_interest_free_friend_loan_and_early_payoff_and_close(debt_db):
    debts = debt_db["debts"]
    balances = debt_db["balances"]
    bank = debt_db["bank"]

    friend_loan = debts.create_debt(
        name="Loan from Rohan",
        lender="Rohan",
        debt_type=DebtType.INFORMAL,
        original_principal=Money.from_major("5000.00", "INR"),
        interest_type=InterestType.NONE,
        start_date=date(2027, 1, 5),
        default_account_id=bank.id,
    )
    debts.record_disbursement(
        friend_loan.id,
        amount=Money.from_major("5000.00", "INR"),
        disbursement_date=date(2027, 1, 5),
    )

    with pytest.raises(ValueError, match="interest-free"):
        debts.record_repayment(
            friend_loan.id,
            payment_date=date(2027, 1, 10),
            interest=Money.from_major("100.00", "INR"),
            interest_category_id=debt_db["interest_cat"].id,
        )

    with pytest.raises(ValueError, match="interest-free"):
        debts.change_interest_rate(
            friend_loan.id,
            effective_date=date(2027, 1, 10),
            annual_interest_rate_bps=500,
        )

    with pytest.raises(ValueError, match="outstanding principal"):
        debts.close_debt(friend_loan.id)

    # Early unlinked full repayment
    debts.record_repayment(
        friend_loan.id,
        payment_date=date(2027, 1, 12),
        principal=Money.from_major("5000.00", "INR"),
    )
    assert balances.get_balance(bank.id).balance == Money.from_major("20000.00", "INR")

    closed = debts.close_debt(friend_loan.id)
    assert closed.status == DebtStatus.CLOSED


def test_pre_existing_debt_opening_balance_and_variable_rates(debt_db):
    debts = debt_db["debts"]
    balances = debt_db["balances"]
    bank = debt_db["bank"]

    existing_loan = debts.create_debt(
        name="Education Loan",
        lender="SBI",
        debt_type=DebtType.EDUCATION_LOAN,
        original_principal=Money.from_major("500000.00", "INR"),
        opening_balance=Money.from_major("200000.00", "INR"),
        interest_type=InterestType.VARIABLE,
        annual_interest_rate_bps=850,
        start_date=date(2025, 6, 1),
        default_account_id=bank.id,
        interest_category_id=debt_db["interest_cat"].id,
    )

    # No fake cash deposit added for pre-existing debt
    assert balances.get_balance(bank.id).balance == Money.from_major("20000.00", "INR")
    assert debts.get_debt_balance(existing_loan.id).outstanding_principal == (
        Money.from_major("200000.00", "INR")
    )

    debts.change_interest_rate(
        existing_loan.id,
        effective_date=date(2027, 1, 1),
        annual_interest_rate_bps=900,
        notes="Annual reset",
    )
    assert debts.get_debt(existing_loan.id).annual_interest_rate_bps == 900
    assert debts.get_rate_as_of(existing_loan.id, as_of=date(2026, 12, 31)) == 850
    assert debts.get_rate_as_of(existing_loan.id, as_of=date(2027, 1, 15)) == 900
    assert len(debts.list_rate_history(existing_loan.id)) == 2


def test_instalments_partial_payments_and_overdue_tracking(debt_db):
    debts = debt_db["debts"]
    bank = debt_db["bank"]

    loan = debts.create_debt(
        name="Auto Loan",
        lender="ICICI",
        debt_type=DebtType.AUTO_LOAN,
        original_principal=Money.from_major("50000.00", "INR"),
        interest_type=InterestType.FIXED,
        annual_interest_rate_bps=900,
        start_date=date(2027, 1, 1),
        default_account_id=bank.id,
        interest_category_id=debt_db["interest_cat"].id,
    )
    debts.record_disbursement(
        loan.id,
        amount=Money.from_major("50000.00", "INR"),
        disbursement_date=date(2027, 1, 1),
    )

    jan = debts.add_instalment(
        loan.id,
        due_date=date(2027, 1, 15),
        principal_due=Money.from_major("10000.00", "INR"),
        interest_due=Money.from_major("1000.00", "INR"),
    )
    feb = debts.add_instalment(
        loan.id,
        due_date=date(2027, 2, 15),
        principal_due=Money.from_major("10000.00", "INR"),
        interest_due=Money.from_major("900.00", "INR"),
    )
    mar = debts.add_instalment(
        loan.id,
        due_date=date(2027, 3, 15),
        principal_due=Money.from_major("10000.00", "INR"),
        interest_due=Money.from_major("800.00", "INR"),
    )
    debts.set_instalment_state(mar.id, DebtInstalmentState.WAIVED)

    # Partial payment on Jan instalment
    debts.record_repayment(
        loan.id,
        payment_date=date(2027, 1, 15),
        principal=Money.from_major("6000.00", "INR"),
        instalment_id=jan.id,
    )
    summary_jan = debts.get_instalment_summary(jan.id, as_of=date(2027, 2, 20))
    assert summary_jan.status == DebtInstalmentStatus.PARTIALLY_PAID
    assert summary_jan.remaining_principal == Money.from_major("4000.00", "INR")
    assert summary_jan.remaining_interest == Money.from_major("1000.00", "INR")

    overdue = debts.list_overdue_instalments(as_of=date(2027, 2, 20), debt_id=loan.id)
    assert [item.instalment.id for item in overdue] == [jan.id, feb.id]

    # Finish paying Jan instalment
    debts.record_repayment(
        loan.id,
        payment_date=date(2027, 2, 21),
        principal=Money.from_major("4000.00", "INR"),
        interest=Money.from_major("1000.00", "INR"),
        instalment_id=jan.id,
    )
    assert (
        debts.get_instalment_summary(jan.id, as_of=date(2027, 2, 22)).status
        == DebtInstalmentStatus.PAID
    )


def test_reversals_corrections_and_historical_debt_balances(debt_db):
    debts = debt_db["debts"]
    balances = debt_db["balances"]
    finance = debt_db["finance"]
    transactions = debt_db["transactions"]
    bank = debt_db["bank"]

    loan = debts.create_debt(
        name="Personal Loan",
        lender="Bank",
        debt_type=DebtType.PERSONAL_LOAN,
        original_principal=Money.from_major("50000.00", "INR"),
        interest_type=InterestType.FIXED,
        annual_interest_rate_bps=1000,
        start_date=date(2027, 1, 1),
        default_account_id=bank.id,
        interest_category_id=debt_db["interest_cat"].id,
    )
    debts.record_disbursement(
        loan.id,
        amount=Money.from_major("50000.00", "INR"),
        disbursement_date=date(2027, 1, 1),
    )

    repayment = debts.record_repayment(
        loan.id,
        payment_date=date(2027, 1, 10),
        principal=Money.from_major("10000.00", "INR"),
        interest=Money.from_major("500.00", "INR"),
    )
    assert repayment.principal_transaction is not None
    assert repayment.interest_transaction is not None

    # Historical balance before repayment
    assert debts.get_debt_balance(
        loan.id, as_of=date(2027, 1, 5)
    ).outstanding_principal == Money.from_major("50000.00", "INR")

    # Reverse principal repayment -> cash and liability both increase by ₹10,000
    reversal = finance.reverse_transaction(
        repayment.principal_transaction.id,
        reason="Payment bounced",
        reversal_date=date(2027, 1, 12),
    )
    assert reversal.debt_id == loan.id
    assert debts.get_debt_balance(loan.id).outstanding_principal == Money.from_major(
        "50000.00", "INR"
    )
    assert balances.get_balance(bank.id).balance == Money.from_major("69500.00", "INR")

    # Correct interest expense from ₹500 to ₹400 preserving debt_id
    finance.correct_transaction(
        repayment.interest_transaction.id,
        Transaction(
            account_id=bank.id,
            category_id=debt_db["interest_cat"].id,
            transaction_type=TransactionType.EXPENSE,
            amount=40_000,
            currency="INR",
            transaction_date=date(2027, 1, 10),
            description="Corrected interest",
        ),
        reason="Bank revised interest",
        correction_date=date(2027, 1, 13),
    )
    assert debts.get_debt_balance(loan.id).interest_paid == Money.from_major(
        "400.00", "INR"
    )
    assert balances.get_balance(bank.id).balance == Money.from_major("69600.00", "INR")

    # Audit snapshots retain debt_id
    audit = transactions.get_audit_history(repayment.principal_transaction.id)
    assert [row["event_type"] for row in audit] == ["created", "reversed"]
    assert json.loads(audit[1]["snapshot_json"])["debt_id"] == loan.id


def test_split_repayment_rolls_back_if_interest_fails(debt_db, monkeypatch):
    debts = debt_db["debts"]
    balances = debt_db["balances"]
    bank = debt_db["bank"]

    loan = debts.create_debt(
        name="Personal Loan",
        lender="Bank",
        debt_type=DebtType.PERSONAL_LOAN,
        original_principal=Money.from_major("20000.00", "INR"),
        interest_type=InterestType.FIXED,
        annual_interest_rate_bps=1000,
        start_date=date(2027, 1, 1),
        default_account_id=bank.id,
        interest_category_id=debt_db["interest_cat"].id,
    )
    debts.record_disbursement(
        loan.id,
        amount=Money.from_major("20000.00", "INR"),
        disbursement_date=date(2027, 1, 1),
    )

    original_record = debts._finance.record_transaction

    def fail_on_interest(transaction):
        if transaction.transaction_type == TransactionType.EXPENSE:
            raise RuntimeError("Simulated interest failure")
        return original_record(transaction)

    monkeypatch.setattr(debts._finance, "record_transaction", fail_on_interest)

    tx_count_before = len(debt_db["transactions"].list_all())
    with pytest.raises(RuntimeError, match="Simulated interest failure"):
        debts.record_repayment(
            loan.id,
            payment_date=date(2027, 2, 1),
            principal=Money.from_major("5000.00", "INR"),
            interest=Money.from_major("500.00", "INR"),
        )

    assert len(debt_db["transactions"].list_all()) == tx_count_before
    summary = debts.get_debt_balance(loan.id)
    assert summary.outstanding_principal == Money.from_major("20000.00", "INR")
    assert summary.principal_repaid == Money.from_major("0.00", "INR")
    assert summary.interest_paid == Money.from_major("0.00", "INR")
    assert balances.get_balance(bank.id).balance == Money.from_major("40000.00", "INR")


def test_over_disbursement_overpayment_and_multi_currency_totals(debt_db):
    debts = debt_db["debts"]

    inr_loan = debts.create_debt(
        name="INR Loan",
        lender="Bank A",
        debt_type=DebtType.PERSONAL_LOAN,
        original_principal=Money.from_major("10000.00", "INR"),
        interest_type=InterestType.NONE,
        start_date=date(2027, 1, 1),
        default_account_id=debt_db["bank"].id,
    )
    debts.record_disbursement(
        inr_loan.id,
        amount=Money.from_major("10000.00", "INR"),
        disbursement_date=date(2027, 1, 1),
    )

    with pytest.raises(ValueError, match="original principal"):
        debts.record_disbursement(
            inr_loan.id,
            amount=Money.from_major("1.00", "INR"),
            disbursement_date=date(2027, 1, 2),
        )

    with pytest.raises(ValueError, match="exceeds outstanding principal"):
        debts.record_repayment(
            inr_loan.id,
            payment_date=date(2027, 1, 3),
            principal=Money.from_major("10001.00", "INR"),
        )

    jp_loan = debts.create_debt(
        name="JPY Loan",
        lender="Bank B",
        debt_type=DebtType.PERSONAL_LOAN,
        original_principal=Money.from_major("50000", "JPY"),
        interest_type=InterestType.NONE,
        start_date=date(2027, 1, 1),
        default_account_id=debt_db["yen_bank"].id,
    )
    debts.record_disbursement(
        jp_loan.id,
        amount=Money.from_major("50000", "JPY"),
        disbursement_date=date(2027, 1, 1),
    )

    assert debts.get_total_liabilities() == {
        "INR": Money.from_major("10000.00", "INR"),
        "JPY": Money.from_major("50000", "JPY"),
    }


def test_reversing_disbursement_reverses_cash_and_debt_impact(debt_db):
    debts = debt_db["debts"]
    balances = debt_db["balances"]
    finance = debt_db["finance"]
    bank = debt_db["bank"]

    loan = debts.create_debt(
        name="Personal Loan",
        lender="Bank",
        debt_type=DebtType.PERSONAL_LOAN,
        original_principal=Money.from_major("50000.00", "INR"),
        interest_type=InterestType.NONE,
        start_date=date(2027, 1, 1),
        default_account_id=bank.id,
    )
    disbursement = debts.record_disbursement(
        loan.id,
        amount=Money.from_major("50000.00", "INR"),
        disbursement_date=date(2027, 1, 1),
    )
    assert balances.get_balance(bank.id).balance == Money.from_major("70000.00", "INR")
    assert debts.get_total_liabilities() == {
        "INR": Money.from_major("50000.00", "INR"),
    }

    reversal = finance.reverse_transaction(
        disbursement.id,
        reason="Loan cancelled before settlement",
        reversal_date=date(2027, 1, 2),
    )
    assert reversal.debt_id == loan.id
    assert balances.get_balance(bank.id).balance == Money.from_major("20000.00", "INR")
    summary = debts.get_debt_balance(loan.id)
    assert summary.disbursed_principal == Money.from_major("0.00", "INR")
    assert summary.outstanding_principal == Money.from_major("0.00", "INR")
    assert debts.get_total_liabilities() == {}


def test_principal_correction_and_instalment_reversal_do_not_double_count(debt_db):
    debts = debt_db["debts"]
    balances = debt_db["balances"]
    finance = debt_db["finance"]
    bank = debt_db["bank"]

    loan = debts.create_debt(
        name="Auto Loan",
        lender="ICICI",
        debt_type=DebtType.AUTO_LOAN,
        original_principal=Money.from_major("50000.00", "INR"),
        interest_type=InterestType.FIXED,
        annual_interest_rate_bps=900,
        start_date=date(2027, 1, 1),
        default_account_id=bank.id,
        interest_category_id=debt_db["interest_cat"].id,
    )
    debts.record_disbursement(
        loan.id,
        amount=Money.from_major("50000.00", "INR"),
        disbursement_date=date(2027, 1, 1),
    )
    inst = debts.add_instalment(
        loan.id,
        due_date=date(2027, 2, 1),
        principal_due=Money.from_major("10000.00", "INR"),
        interest_due=Money.from_major("1000.00", "INR"),
    )

    repayment = debts.record_repayment(
        loan.id,
        payment_date=date(2027, 2, 1),
        principal=Money.from_major("10000.00", "INR"),
        interest=Money.from_major("1000.00", "INR"),
        instalment_id=inst.id,
    )
    assert repayment.principal_transaction is not None
    assert (
        debts.get_instalment_summary(inst.id, as_of=date(2027, 2, 2)).status
        == DebtInstalmentStatus.PAID
    )

    # Correct principal from ₹10,000 down to ₹7,500; must NOT count ₹17,500
    # and must preserve the original instalment link when omitted.
    finance.correct_transaction(
        repayment.principal_transaction.id,
        Transaction(
            account_id=bank.id,
            transaction_type=TransactionType.DEBT_PRINCIPAL_REPAYMENT,
            amount=750_000,
            currency="INR",
            transaction_date=date(2027, 2, 1),
            description="Corrected principal",
            debt_id=loan.id,
        ),
        reason="Wrong principal entered",
        correction_date=date(2027, 2, 2),
    )

    summary = debts.get_debt_balance(loan.id)
    assert summary.principal_repaid == Money.from_major("7500.00", "INR")
    assert summary.outstanding_principal == Money.from_major("42500.00", "INR")
    assert summary.interest_paid == Money.from_major("1000.00", "INR")
    # Cash: 20,000 + 50,000 - 7,500 - 1,000 = 61,500
    assert balances.get_balance(bank.id).balance == Money.from_major("61500.00", "INR")

    inst_summary = debts.get_instalment_summary(inst.id, as_of=date(2027, 2, 3))
    assert inst_summary.status == DebtInstalmentStatus.PARTIALLY_PAID
    assert inst_summary.principal_paid == Money.from_major("7500.00", "INR")
    assert inst_summary.remaining_principal == Money.from_major("2500.00", "INR")
    assert inst_summary.remaining_interest == Money.from_major("0.00", "INR")
    assert inst_summary.payment_count == 2  # 1 effective principal + 1 interest

    # Full principal with zero interest on a second instalment is still PARTIALLY_PAID
    inst2 = debts.add_instalment(
        loan.id,
        due_date=date(2027, 3, 1),
        principal_due=Money.from_major("5000.00", "INR"),
        interest_due=Money.from_major("500.00", "INR"),
    )
    inst2_payment = debts.record_repayment(
        loan.id,
        payment_date=date(2027, 3, 1),
        principal=Money.from_major("5000.00", "INR"),
        instalment_id=inst2.id,
    )
    assert inst2_payment.principal_transaction is not None
    assert (
        debts.get_instalment_summary(inst2.id, as_of=date(2027, 3, 2)).status
        == DebtInstalmentStatus.PARTIALLY_PAID
    )

    # Reversing that principal payment restores principal outstanding and OVERDUE status
    finance.reverse_transaction(
        inst2_payment.principal_transaction.id,
        reason="Cheque returned",
        reversal_date=date(2027, 3, 2),
    )
    assert debts.get_debt_balance(loan.id).outstanding_principal == Money.from_major(
        "42500.00", "INR"
    )
    inst2_after = debts.get_instalment_summary(inst2.id, as_of=date(2027, 3, 2))
    assert inst2_after.status == DebtInstalmentStatus.OVERDUE
    assert inst2_after.principal_paid == Money.from_major("0.00", "INR")
    assert inst2_after.remaining_principal == Money.from_major("5000.00", "INR")


def test_backdated_rate_change_preserves_history_and_latest_rate(debt_db):
    debts = debt_db["debts"]

    loan = debts.create_debt(
        name="Home Loan",
        lender="SBI",
        debt_type=DebtType.MORTGAGE,
        original_principal=Money.from_major("500000.00", "INR"),
        interest_type=InterestType.VARIABLE,
        annual_interest_rate_bps=800,
        start_date=date(2025, 1, 1),
    )
    initial = debts.list_rate_history(loan.id)[0]

    debts.change_interest_rate(
        loan.id,
        effective_date=date(2027, 1, 1),
        annual_interest_rate_bps=925,
        notes="2027 reset",
    )
    debts.change_interest_rate(
        loan.id,
        effective_date=date(2026, 1, 1),
        annual_interest_rate_bps=850,
        notes="Backfilled 2026 reset",
    )

    history = debts.list_rate_history(loan.id)
    assert history[0] == initial
    assert [r.annual_interest_rate_bps for r in history] == [800, 850, 925]
    assert debts.get_debt(loan.id).annual_interest_rate_bps == 925
    assert debts.get_rate_as_of(loan.id, as_of=date(2025, 6, 1)) == 800
    assert debts.get_rate_as_of(loan.id, as_of=date(2026, 6, 1)) == 850
    assert debts.get_rate_as_of(loan.id, as_of=date(2027, 6, 1)) == 925
