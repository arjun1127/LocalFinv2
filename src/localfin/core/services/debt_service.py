"""High-level operations for debt, liability and repayment management."""

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, replace
from datetime import date, datetime
from uuid import uuid4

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
from localfin.core.money import Money
from localfin.core.services.finance_service import FinanceService
from localfin.db.repositories.debt import (
    DebtInstalmentRepository,
    DebtRateHistoryRepository,
    DebtRepository,
)
from localfin.db.repositories.errors import RecordNotFoundError
from localfin.db.repositories.transactions import TransactionRepository


@dataclass(frozen=True, slots=True)
class DebtBalanceSummary:
    """Computed principal and interest figures for a debt."""

    debt: Debt
    opening_balance: Money
    disbursed_principal: Money
    principal_repaid: Money
    interest_paid: Money
    outstanding_principal: Money


@dataclass(frozen=True, slots=True)
class DebtInstalmentSummary:
    """Computed payment progress for a scheduled repayment instalment."""

    instalment: DebtInstalment
    principal_paid: Money
    interest_paid: Money
    remaining_principal: Money
    remaining_interest: Money
    status: DebtInstalmentStatus
    payment_count: int


@dataclass(frozen=True, slots=True)
class DebtRepaymentResult:
    """Transactions created by a principal and/or interest repayment."""

    principal_transaction: Transaction | None
    interest_transaction: Transaction | None


class DebtService:
    """Coordinate debt accounts, rate history, instalments and repayments."""

    def __init__(self, connection: sqlite3.Connection) -> None:
        self._connection = connection
        self._debts = DebtRepository(connection)
        self._rates = DebtRateHistoryRepository(connection)
        self._instalments = DebtInstalmentRepository(connection)
        self._transactions = TransactionRepository(connection)
        self._finance = FinanceService(connection)

    @contextmanager
    def _atomic_operation(self) -> Iterator[None]:
        """Keep service operations atomic without committing caller work."""
        started_transaction = not self._connection.in_transaction

        if started_transaction:
            self._connection.execute("BEGIN IMMEDIATE")

        savepoint = f"localfin_debt_{uuid4().hex}"
        self._connection.execute(f"SAVEPOINT {savepoint}")

        try:
            yield
        except BaseException:
            self._connection.execute(f"ROLLBACK TO SAVEPOINT {savepoint}")
            self._connection.execute(f"RELEASE SAVEPOINT {savepoint}")

            if started_transaction:
                self._connection.rollback()

            raise
        else:
            self._connection.execute(f"RELEASE SAVEPOINT {savepoint}")

    # ---------------------------------------------------------
    # Debt accounts
    # ---------------------------------------------------------

    def create_debt(
        self,
        *,
        name: str,
        lender: str,
        debt_type: DebtType,
        original_principal: Money,
        interest_type: InterestType,
        start_date: date,
        annual_interest_rate_bps: int = 0,
        opening_balance: Money | None = None,
        maturity_date: date | None = None,
        default_account_id: str | None = None,
        interest_category_id: str | None = None,
        notes: str = "",
    ) -> Debt:
        """Create a debt account and seed its initial interest-rate history."""
        if not isinstance(original_principal, Money):
            raise TypeError("original_principal must be a Money instance")

        opening_minor = 0
        if opening_balance is not None:
            if not isinstance(opening_balance, Money):
                raise TypeError("opening_balance must be a Money instance")
            if opening_balance.currency != original_principal.currency:
                raise ValueError(
                    "opening_balance currency must match original_principal currency"
                )
            opening_minor = opening_balance.minor_units

        debt = Debt(
            name=name,
            lender=lender,
            debt_type=debt_type,
            original_principal=original_principal.minor_units,
            opening_balance=opening_minor,
            currency=original_principal.currency,
            interest_type=interest_type,
            annual_interest_rate_bps=annual_interest_rate_bps,
            start_date=start_date,
            maturity_date=maturity_date,
            default_account_id=default_account_id,
            interest_category_id=interest_category_id,
            notes=notes,
        )

        with self._atomic_operation():
            created = self._debts.create(debt)
            if created.interest_type != InterestType.NONE:
                self._rates.record(
                    DebtRateChange(
                        debt_id=created.id,
                        effective_date=created.start_date,
                        annual_interest_rate_bps=created.annual_interest_rate_bps,
                        notes="Initial rate",
                    )
                )
            return created

    def get_debt(self, debt_id: str) -> Debt:
        debt = self._debts.get_by_id(debt_id)

        if debt is None:
            raise RecordNotFoundError(f"Debt not found: {debt_id}")

        return debt

    def list_debts(
        self,
        *,
        status: DebtStatus | None = None,
        debt_type: DebtType | None = None,
        currency: str | None = None,
    ) -> list[Debt]:
        return self._debts.list_all(
            status=status,
            debt_type=debt_type,
            currency=currency,
        )

    def update_debt(self, debt: Debt) -> Debt:
        if not isinstance(debt, Debt):
            raise TypeError("debt must be a Debt instance")

        with self._atomic_operation():
            return self._debts.update(debt)

    def close_debt(self, debt_id: str) -> Debt:
        """Close a debt once its outstanding principal is zero."""
        with self._atomic_operation():
            debt = self.get_debt(debt_id)
            balance = self.get_debt_balance(debt_id)

            if balance.outstanding_principal.minor_units > 0:
                raise ValueError(
                    "Cannot close a debt with an outstanding principal balance"
                )

            if debt.status == DebtStatus.CLOSED:
                return debt

            return self._debts.update(replace(debt, status=DebtStatus.CLOSED))

    # ---------------------------------------------------------
    # Variable interest rate history
    # ---------------------------------------------------------

    def change_interest_rate(
        self,
        debt_id: str,
        *,
        effective_date: date,
        annual_interest_rate_bps: int,
        notes: str = "",
    ) -> DebtRateChange:
        """Record an append-only interest-rate change and update current rate."""
        if not isinstance(effective_date, date) or isinstance(effective_date, datetime):
            raise TypeError("effective_date must be a date")

        with self._atomic_operation():
            debt = self.get_debt(debt_id)

            if debt.interest_type == InterestType.NONE and annual_interest_rate_bps > 0:
                raise ValueError("Cannot set a non-zero rate on an interest-free debt")

            rate_change = DebtRateChange(
                debt_id=debt.id,
                effective_date=effective_date,
                annual_interest_rate_bps=annual_interest_rate_bps,
                notes=notes,
            )
            recorded = self._rates.record(rate_change)

            history = self._rates.list_for_debt(debt.id)
            latest_rate = history[-1].annual_interest_rate_bps
            if latest_rate != debt.annual_interest_rate_bps:
                self._debts.update(replace(debt, annual_interest_rate_bps=latest_rate))

            return recorded

    def list_rate_history(self, debt_id: str) -> list[DebtRateChange]:
        self.get_debt(debt_id)
        return self._rates.list_for_debt(debt_id)

    def get_rate_as_of(
        self,
        debt_id: str,
        *,
        as_of: date,
    ) -> int:
        debt = self.get_debt(debt_id)
        entry = self._rates.get_rate_as_of(debt_id, as_of=as_of)
        return (
            entry.annual_interest_rate_bps
            if entry is not None
            else debt.annual_interest_rate_bps
        )

    # ---------------------------------------------------------
    # Flexible repayment instalments
    # ---------------------------------------------------------

    def add_instalment(
        self,
        debt_id: str,
        *,
        due_date: date,
        principal_due: Money | None = None,
        interest_due: Money | None = None,
    ) -> DebtInstalment:
        """Add a scheduled repayment instalment split into principal and interest."""
        if not isinstance(due_date, date) or isinstance(due_date, datetime):
            raise TypeError("due_date must be a date")

        if principal_due is None and interest_due is None:
            raise ValueError("Provide principal_due and/or interest_due")

        with self._atomic_operation():
            debt = self.get_debt(debt_id)

            principal_minor = 0
            if principal_due is not None:
                if not isinstance(principal_due, Money):
                    raise TypeError("principal_due must be a Money instance")
                if principal_due.currency != debt.currency:
                    raise ValueError("principal_due currency must match debt currency")
                principal_minor = principal_due.minor_units

            interest_minor = 0
            if interest_due is not None:
                if not isinstance(interest_due, Money):
                    raise TypeError("interest_due must be a Money instance")
                if interest_due.currency != debt.currency:
                    raise ValueError("interest_due currency must match debt currency")
                interest_minor = interest_due.minor_units

            if debt.interest_type == InterestType.NONE and interest_minor > 0:
                raise ValueError("Interest-free debts cannot have interest_due > 0")

            instalment = DebtInstalment(
                debt_id=debt.id,
                due_date=due_date,
                currency=debt.currency,
                principal_due=principal_minor,
                interest_due=interest_minor,
            )
            return self._instalments.create(instalment)

    def get_instalment(self, instalment_id: str) -> DebtInstalment:
        instalment = self._instalments.get_by_id(instalment_id)

        if instalment is None:
            raise RecordNotFoundError(f"Debt instalment not found: {instalment_id}")

        return instalment

    def list_instalments(
        self,
        debt_id: str,
        *,
        from_date: date | None = None,
        through_date: date | None = None,
        state: DebtInstalmentState | None = None,
    ) -> list[DebtInstalment]:
        self.get_debt(debt_id)
        return self._instalments.list_for_debt(
            debt_id,
            from_date=from_date,
            through_date=through_date,
            state=state,
        )

    def set_instalment_state(
        self,
        instalment_id: str,
        state: DebtInstalmentState,
    ) -> DebtInstalment:
        with self._atomic_operation():
            return self._instalments.set_state(instalment_id, state)

    # ---------------------------------------------------------
    # Disbursements and repayments (posted to single ledger)
    # ---------------------------------------------------------

    def record_disbursement(
        self,
        debt_id: str,
        *,
        amount: Money,
        disbursement_date: date,
        account_id: str | None = None,
        description: str = "",
    ) -> Transaction:
        """Record loan proceeds received into a cash/bank account (NOT income)."""
        if not isinstance(amount, Money):
            raise TypeError("amount must be a Money instance")

        if amount.minor_units <= 0:
            raise ValueError("Disbursement amount must be greater than zero")

        if not isinstance(disbursement_date, date) or isinstance(
            disbursement_date, datetime
        ):
            raise TypeError("disbursement_date must be a date")

        if not isinstance(description, str):
            raise TypeError("description must be a string")

        with self._atomic_operation():
            debt = self.get_debt(debt_id)

            if debt.status != DebtStatus.ACTIVE:
                raise ValueError("Cannot disburse funds for a closed debt")

            if amount.currency != debt.currency:
                raise ValueError("Disbursement currency must match the debt currency")

            target_account_id = account_id or debt.default_account_id
            if not target_account_id:
                raise ValueError("An account_id is required to receive loan proceeds")

            current = self.get_debt_balance(debt.id)
            total_disbursed = (
                debt.opening_balance
                + current.disbursed_principal.minor_units
                + amount.minor_units
            )
            if total_disbursed > debt.original_principal:
                raise ValueError("Disbursement exceeds the debt's original principal")

            transaction = Transaction(
                account_id=target_account_id,
                transaction_type=TransactionType.LOAN_PROCEEDS,
                amount=amount.minor_units,
                currency=amount.currency,
                transaction_date=disbursement_date,
                description=description.strip() or f"Loan proceeds: {debt.name}",
                debt_id=debt.id,
            )

            return self._finance.record_transaction(transaction)

    def record_repayment(
        self,
        debt_id: str,
        *,
        payment_date: date,
        principal: Money | None = None,
        interest: Money | None = None,
        account_id: str | None = None,
        interest_category_id: str | None = None,
        instalment_id: str | None = None,
        description: str = "",
    ) -> DebtRepaymentResult:
        """Record principal and/or interest repayments atomically.

        - Principal repayment reduces cash and liability (NOT an expense).
        - Interest payment reduces cash and records an EXPENSE transaction.
        """
        if not isinstance(payment_date, date) or isinstance(payment_date, datetime):
            raise TypeError("payment_date must be a date")

        if not isinstance(description, str):
            raise TypeError("description must be a string")

        if principal is not None:
            if not isinstance(principal, Money):
                raise TypeError("principal must be a Money instance")
            if principal.minor_units < 0:
                raise ValueError("Principal repayment cannot be negative")

        if interest is not None:
            if not isinstance(interest, Money):
                raise TypeError("interest must be a Money instance")
            if interest.minor_units < 0:
                raise ValueError("Interest payment cannot be negative")

        principal_minor = principal.minor_units if principal is not None else 0
        interest_minor = interest.minor_units if interest is not None else 0

        if principal_minor == 0 and interest_minor == 0:
            raise ValueError(
                "Provide a positive principal and/or interest repayment amount"
            )

        with self._atomic_operation():
            debt = self.get_debt(debt_id)

            if debt.status != DebtStatus.ACTIVE:
                raise ValueError("Cannot record repayment for a closed debt")

            if principal is not None and principal.currency != debt.currency:
                raise ValueError("Principal currency must match the debt currency")

            if interest is not None and interest.currency != debt.currency:
                raise ValueError("Interest currency must match the debt currency")

            if debt.interest_type == InterestType.NONE and interest_minor > 0:
                raise ValueError(
                    "Cannot record interest payments for an interest-free debt"
                )

            paying_account_id = account_id or debt.default_account_id
            if not paying_account_id:
                raise ValueError("An account_id is required to record a repayment")

            if instalment_id is not None:
                instalment = self.get_instalment(instalment_id)
                if instalment.debt_id != debt.id:
                    raise ValueError(
                        "Debt instalment does not belong to the specified debt"
                    )
                if instalment.state != DebtInstalmentState.OPEN:
                    raise ValueError(
                        "Cannot record repayment for a waived or cancelled instalment"
                    )

            if principal_minor > 0:
                balance = self.get_debt_balance(debt.id)
                if principal_minor > balance.outstanding_principal.minor_units:
                    raise ValueError(
                        "Principal repayment exceeds outstanding principal"
                    )

            resolved_interest_category = (
                interest_category_id or debt.interest_category_id
            )
            if interest_minor > 0 and not resolved_interest_category:
                raise ValueError(
                    "An expense category is required for interest payments"
                )

            label = description.strip() or f"Debt repayment: {debt.name}"
            principal_tx: Transaction | None = None
            interest_tx: Transaction | None = None

            if principal_minor > 0:
                principal_tx = self._finance.record_transaction(
                    Transaction(
                        account_id=paying_account_id,
                        transaction_type=TransactionType.DEBT_PRINCIPAL_REPAYMENT,
                        amount=principal_minor,
                        currency=debt.currency,
                        transaction_date=payment_date,
                        description=f"{label} (principal)",
                        debt_id=debt.id,
                        debt_instalment_id=instalment_id,
                    )
                )

            if interest_minor > 0:
                interest_tx = self._finance.record_transaction(
                    Transaction(
                        account_id=paying_account_id,
                        category_id=resolved_interest_category,
                        transaction_type=TransactionType.EXPENSE,
                        amount=interest_minor,
                        currency=debt.currency,
                        transaction_date=payment_date,
                        description=f"{label} (interest)",
                        debt_id=debt.id,
                        debt_instalment_id=instalment_id,
                    )
                )

            return DebtRepaymentResult(
                principal_transaction=principal_tx,
                interest_transaction=interest_tx,
            )

    # ---------------------------------------------------------
    # Balances, summaries and overdue tracking
    # ---------------------------------------------------------

    def get_debt_balance(
        self,
        debt_id: str,
        *,
        as_of: date | None = None,
    ) -> DebtBalanceSummary:
        """Calculate principal disbursed, repaid, interest paid and outstanding."""
        if as_of is not None and (
            not isinstance(as_of, date) or isinstance(as_of, datetime)
        ):
            raise TypeError("as_of must be a date or None")

        debt = self.get_debt(debt_id)
        active = self._transactions.list_active_debt_transactions(debt.id, as_of=as_of)

        disbursed = sum(
            tx.amount
            for tx in active
            if tx.transaction_type == TransactionType.LOAN_PROCEEDS
        )
        principal_repaid = sum(
            tx.amount
            for tx in active
            if tx.transaction_type == TransactionType.DEBT_PRINCIPAL_REPAYMENT
        )
        interest_paid = sum(
            tx.amount for tx in active if tx.transaction_type == TransactionType.EXPENSE
        )
        outstanding = max(0, debt.opening_balance + disbursed - principal_repaid)

        return DebtBalanceSummary(
            debt=debt,
            opening_balance=Money(
                minor_units=debt.opening_balance,
                currency=debt.currency,
            ),
            disbursed_principal=Money(minor_units=disbursed, currency=debt.currency),
            principal_repaid=Money(
                minor_units=principal_repaid, currency=debt.currency
            ),
            interest_paid=Money(minor_units=interest_paid, currency=debt.currency),
            outstanding_principal=Money(
                minor_units=outstanding, currency=debt.currency
            ),
        )

    def get_instalment_summary(
        self,
        instalment_id: str,
        *,
        as_of: date,
    ) -> DebtInstalmentSummary:
        if not isinstance(as_of, date) or isinstance(as_of, datetime):
            raise TypeError("as_of must be a date")

        instalment = self.get_instalment(instalment_id)
        payments = self._transactions.list_active_debt_instalment_payments(
            instalment_id
        )

        principal_paid = sum(
            tx.amount
            for tx in payments
            if tx.transaction_type == TransactionType.DEBT_PRINCIPAL_REPAYMENT
        )
        interest_paid = sum(
            tx.amount
            for tx in payments
            if tx.transaction_type == TransactionType.EXPENSE
        )

        if instalment.state == DebtInstalmentState.OPEN:
            remaining_principal = max(0, instalment.principal_due - principal_paid)
            remaining_interest = max(0, instalment.interest_due - interest_paid)
        else:
            remaining_principal = 0
            remaining_interest = 0

        return DebtInstalmentSummary(
            instalment=instalment,
            principal_paid=Money(
                minor_units=principal_paid, currency=instalment.currency
            ),
            interest_paid=Money(
                minor_units=interest_paid, currency=instalment.currency
            ),
            remaining_principal=Money(
                minor_units=remaining_principal, currency=instalment.currency
            ),
            remaining_interest=Money(
                minor_units=remaining_interest, currency=instalment.currency
            ),
            status=instalment.payment_status(
                principal_paid,
                interest_paid,
                as_of=as_of,
            ),
            payment_count=len(payments),
        )

    def list_overdue_instalments(
        self,
        *,
        as_of: date,
        debt_id: str | None = None,
    ) -> list[DebtInstalmentSummary]:
        """Return open instalments past due date that are not yet fully paid."""
        if not isinstance(as_of, date) or isinstance(as_of, datetime):
            raise TypeError("as_of must be a date")

        if debt_id is not None:
            self.get_debt(debt_id)
            instalments = self._instalments.list_for_debt(
                debt_id,
                state=DebtInstalmentState.OPEN,
            )
        else:
            instalments = self._instalments.list_all(state=DebtInstalmentState.OPEN)

        overdue: list[DebtInstalmentSummary] = []

        for instalment in instalments:
            if instalment.due_date >= as_of:
                continue
            summary = self.get_instalment_summary(instalment.id, as_of=as_of)
            if summary.status in (
                DebtInstalmentStatus.OVERDUE,
                DebtInstalmentStatus.PARTIALLY_PAID,
            ):
                overdue.append(summary)

        return overdue

    def get_total_liabilities(
        self,
        *,
        as_of: date | None = None,
    ) -> dict[str, Money]:
        """Return total outstanding principal grouped by currency."""
        totals: dict[str, int] = {}

        for debt in self._debts.list_all():
            summary = self.get_debt_balance(debt.id, as_of=as_of)
            if summary.outstanding_principal.minor_units > 0:
                totals[debt.currency] = (
                    totals.get(debt.currency, 0)
                    + summary.outstanding_principal.minor_units
                )

        return {
            currency: Money(minor_units=amount, currency=currency)
            for currency, amount in sorted(totals.items())
        }
