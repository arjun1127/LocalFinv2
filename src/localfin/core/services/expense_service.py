"""High-level operations for managing expected and actual expenses."""

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date, datetime
from uuid import uuid4

from localfin.core.models.expense import (
    ExpenseFrequency,
    ExpenseOccurrence,
    ExpenseOccurrenceState,
    ExpensePaymentStatus,
    ExpenseSchedule,
)
from localfin.core.models.transaction import Transaction, TransactionType
from localfin.core.money import Money
from localfin.core.services.finance_service import FinanceService
from localfin.db.repositories.errors import RecordNotFoundError
from localfin.db.repositories.expense import (
    ExpenseOccurrenceRepository,
    ExpenseScheduleRepository,
)
from localfin.db.repositories.transactions import TransactionRepository


@dataclass(frozen=True, slots=True)
class ExpenseOccurrenceSummary:
    """Computed payment progress for a single expense occurrence."""

    occurrence: ExpenseOccurrence
    paid_amount: Money
    remaining_amount: Money
    status: ExpensePaymentStatus
    payment_count: int


class ExpenseService:
    """Coordinate expense schedules, occurrences and multiple payments."""

    def __init__(self, connection: sqlite3.Connection) -> None:
        self._connection = connection
        self._schedules = ExpenseScheduleRepository(connection)
        self._occurrences = ExpenseOccurrenceRepository(connection)
        self._transactions = TransactionRepository(connection)
        self._finance = FinanceService(connection)

    @contextmanager
    def _atomic_operation(self) -> Iterator[None]:
        """Keep service operations atomic without committing caller work."""
        started_transaction = not self._connection.in_transaction

        if started_transaction:
            self._connection.execute("BEGIN IMMEDIATE")

        savepoint = f"localfin_expense_{uuid4().hex}"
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
    # Expense schedules
    # ---------------------------------------------------------

    def create_schedule(
        self,
        *,
        name: str,
        frequency: ExpenseFrequency,
        expected_amount: Money,
        category_id: str,
        paying_account_id: str,
        start_date: date,
        interval_count: int = 1,
        end_date: date | None = None,
    ) -> ExpenseSchedule:
        """Create a recurring or one-time expected expense schedule."""
        if not isinstance(expected_amount, Money):
            raise TypeError("expected_amount must be a Money instance")

        if not isinstance(start_date, date) or isinstance(start_date, datetime):
            raise TypeError("start_date must be a date")

        if end_date is not None and (
            not isinstance(end_date, date) or isinstance(end_date, datetime)
        ):
            raise TypeError("end_date must be a date or None")

        schedule = ExpenseSchedule(
            name=name,
            frequency=frequency,
            expected_amount=expected_amount.minor_units,
            currency=expected_amount.currency,
            category_id=category_id,
            paying_account_id=paying_account_id,
            start_date=start_date,
            interval_count=interval_count,
            end_date=end_date,
        )

        with self._atomic_operation():
            return self._schedules.create(schedule)

    def get_schedule(self, schedule_id: str) -> ExpenseSchedule:
        schedule = self._schedules.get_by_id(schedule_id)

        if schedule is None:
            raise RecordNotFoundError(f"Expense schedule not found: {schedule_id}")

        return schedule

    def list_schedules(
        self,
        *,
        category_id: str | None = None,
        paying_account_id: str | None = None,
        include_inactive: bool = False,
    ) -> list[ExpenseSchedule]:
        return self._schedules.list_all(
            category_id=category_id,
            paying_account_id=paying_account_id,
            include_inactive=include_inactive,
        )

    def update_schedule(self, schedule: ExpenseSchedule) -> ExpenseSchedule:
        if not isinstance(schedule, ExpenseSchedule):
            raise TypeError("schedule must be an ExpenseSchedule instance")

        with self._atomic_operation():
            return self._schedules.update(schedule)

    # ---------------------------------------------------------
    # Expected expense occurrences
    # ---------------------------------------------------------

    def generate_occurrences(
        self,
        schedule_id: str,
        *,
        through_date: date,
        from_date: date | None = None,
    ) -> list[ExpenseOccurrence]:
        """Generate missing expected occurrences for a schedule."""
        if not isinstance(through_date, date) or isinstance(through_date, datetime):
            raise TypeError("through_date must be a date")

        if from_date is not None and (
            not isinstance(from_date, date) or isinstance(from_date, datetime)
        ):
            raise TypeError("from_date must be a date or None")

        self.get_schedule(schedule_id)

        with self._atomic_operation():
            return self._occurrences.generate_for_schedule(
                schedule_id,
                through_date=through_date,
                from_date=from_date,
            )

    def get_occurrence(self, occurrence_id: str) -> ExpenseOccurrence:
        occurrence = self._occurrences.get_by_id(occurrence_id)

        if occurrence is None:
            raise RecordNotFoundError(f"Expense occurrence not found: {occurrence_id}")

        return occurrence

    def list_occurrences_for_schedule(
        self,
        schedule_id: str,
        *,
        from_date: date | None = None,
        through_date: date | None = None,
        state: ExpenseOccurrenceState | None = None,
    ) -> list[ExpenseOccurrence]:
        self.get_schedule(schedule_id)

        return self._occurrences.list_for_schedule(
            schedule_id,
            from_date=from_date,
            through_date=through_date,
            state=state,
        )

    def set_occurrence_state(
        self,
        occurrence_id: str,
        state: ExpenseOccurrenceState,
    ) -> ExpenseOccurrence:
        with self._atomic_operation():
            return self._occurrences.set_state(occurrence_id, state)

    # ---------------------------------------------------------
    # Actual expense payments (multiple payments supported)
    # ---------------------------------------------------------

    def record_payment(
        self,
        occurrence_id: str,
        *,
        amount: Money,
        payment_date: date,
        description: str = "",
        paying_account_id: str | None = None,
    ) -> Transaction:
        """Record an expense payment against an expected occurrence.

        Multiple effective payments may be linked to one occurrence
        (for example, partial payments or installments).
        """
        if not isinstance(amount, Money):
            raise TypeError("amount must be a Money instance")

        if amount.minor_units <= 0:
            raise ValueError("Payment amount must be greater than zero")

        if not isinstance(payment_date, date) or isinstance(payment_date, datetime):
            raise TypeError("payment_date must be a date")

        if not isinstance(description, str):
            raise TypeError("description must be a string")

        if paying_account_id is not None and (
            not isinstance(paying_account_id, str) or not paying_account_id.strip()
        ):
            raise ValueError("paying_account_id must be a non-empty string or None")

        with self._atomic_operation():
            occurrence = self.get_occurrence(occurrence_id)

            if occurrence.state != ExpenseOccurrenceState.OPEN:
                raise ValueError(
                    "Cannot record payment for a skipped or cancelled occurrence"
                )

            schedule = self.get_schedule(occurrence.schedule_id)

            if amount.currency != occurrence.currency:
                raise ValueError("Payment currency must match the occurrence currency")

            transaction = Transaction(
                account_id=paying_account_id or schedule.paying_account_id,
                category_id=schedule.category_id,
                transaction_type=TransactionType.EXPENSE,
                amount=amount.minor_units,
                currency=amount.currency,
                transaction_date=payment_date,
                description=description.strip() or f"Expense payment: {schedule.name}",
                expense_occurrence_id=occurrence.id,
            )

            return self._finance.record_transaction(transaction)

    def get_paid_amount(self, occurrence_id: str) -> Money:
        """Return total effective payments recorded for an occurrence."""
        occurrence = self.get_occurrence(occurrence_id)
        payments = self._transactions.list_active_expense_payments_for_occurrence(
            occurrence_id
        )
        paid_minor_units = sum(payment.amount for payment in payments)

        return Money(minor_units=paid_minor_units, currency=occurrence.currency)

    def get_remaining_amount(self, occurrence_id: str) -> Money:
        """Return unpaid amount remaining for an occurrence (zero when paid/overpaid)."""
        occurrence = self.get_occurrence(occurrence_id)
        if occurrence.state != ExpenseOccurrenceState.OPEN:
            return Money(minor_units=0, currency=occurrence.currency)

        paid = self.get_paid_amount(occurrence_id)
        remaining = max(0, occurrence.expected_amount - paid.minor_units)

        return Money(minor_units=remaining, currency=occurrence.currency)

    def get_payment_status(
        self,
        occurrence_id: str,
        *,
        as_of: date,
    ) -> ExpensePaymentStatus:
        """Calculate an occurrence's payment status as of a given date."""
        if not isinstance(as_of, date) or isinstance(as_of, datetime):
            raise TypeError("as_of must be a date")

        occurrence = self.get_occurrence(occurrence_id)
        payments = self._transactions.list_active_expense_payments_for_occurrence(
            occurrence_id
        )
        paid_amount = sum(payment.amount for payment in payments)

        return occurrence.payment_status(paid_amount, as_of=as_of)

    def get_occurrence_summary(
        self,
        occurrence_id: str,
        *,
        as_of: date,
    ) -> ExpenseOccurrenceSummary:
        """Return expected, paid, remaining amounts and status for one occurrence."""
        if not isinstance(as_of, date) or isinstance(as_of, datetime):
            raise TypeError("as_of must be a date")

        occurrence = self.get_occurrence(occurrence_id)
        payments = self._transactions.list_active_expense_payments_for_occurrence(
            occurrence_id
        )
        paid_minor_units = sum(payment.amount for payment in payments)

        if occurrence.state == ExpenseOccurrenceState.OPEN:
            remaining_minor_units = max(
                0, occurrence.expected_amount - paid_minor_units
            )
        else:
            remaining_minor_units = 0

        return ExpenseOccurrenceSummary(
            occurrence=occurrence,
            paid_amount=Money(
                minor_units=paid_minor_units,
                currency=occurrence.currency,
            ),
            remaining_amount=Money(
                minor_units=remaining_minor_units,
                currency=occurrence.currency,
            ),
            status=occurrence.payment_status(paid_minor_units, as_of=as_of),
            payment_count=len(payments),
        )

    def list_outstanding_expenses(
        self,
        *,
        as_of: date,
        through_date: date | None = None,
    ) -> list[ExpenseOccurrenceSummary]:
        """Return open expense occurrences with remaining unpaid amounts."""
        if not isinstance(as_of, date) or isinstance(as_of, datetime):
            raise TypeError("as_of must be a date")

        if through_date is not None and (
            not isinstance(through_date, date) or isinstance(through_date, datetime)
        ):
            raise TypeError("through_date must be a date or None")

        occurrences = self._occurrences.list_all(
            through_date=through_date,
            state=ExpenseOccurrenceState.OPEN,
        )

        summaries: list[ExpenseOccurrenceSummary] = []

        for occurrence in occurrences:
            summary = self.get_occurrence_summary(occurrence.id, as_of=as_of)
            if summary.remaining_amount.minor_units > 0:
                summaries.append(summary)

        return summaries

    def get_outstanding_totals(
        self,
        *,
        as_of: date,
        through_date: date | None = None,
    ) -> dict[str, Money]:
        """Return total outstanding expense amounts grouped by currency."""
        totals: dict[str, int] = {}

        for summary in self.list_outstanding_expenses(
            as_of=as_of,
            through_date=through_date,
        ):
            currency = summary.remaining_amount.currency
            totals[currency] = (
                totals.get(currency, 0) + summary.remaining_amount.minor_units
            )

        return {
            currency: Money(minor_units=amount, currency=currency)
            for currency, amount in sorted(totals.items())
        }
