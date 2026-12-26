"""High-level operations for managing expected income."""

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import date, datetime
from uuid import uuid4

from localfin.core.models.income import (
    IncomeFrequency,
    IncomeOccurrence,
    IncomeOccurrenceState,
    IncomePaymentStatus,
    IncomeSchedule,
    IncomeSource,
    IncomeSourceType,
)
from localfin.core.models.transaction import Transaction, TransactionType
from localfin.core.money import Money
from localfin.core.services.finance_service import FinanceService
from localfin.db.repositories.errors import RecordNotFoundError
from localfin.db.repositories.income import (
    IncomeOccurrenceRepository,
    IncomeScheduleRepository,
    IncomeSourceRepository,
)
from localfin.db.repositories.transactions import TransactionRepository


class IncomeService:
    """Coordinate income sources, schedules and expected occurrences."""

    def __init__(self, connection: sqlite3.Connection) -> None:
        self._connection = connection
        self._sources = IncomeSourceRepository(connection)
        self._schedules = IncomeScheduleRepository(connection)
        self._occurrences = IncomeOccurrenceRepository(connection)
        self._transactions = TransactionRepository(connection)
        self._finance = FinanceService(connection)

    @contextmanager
    def _atomic_operation(self) -> Iterator[None]:
        """Keep service operations atomic without committing caller work."""
        started_transaction = not self._connection.in_transaction

        if started_transaction:
            self._connection.execute("BEGIN IMMEDIATE")

        savepoint = f"localfin_income_{uuid4().hex}"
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
    # Income sources
    # ---------------------------------------------------------

    def create_source(
        self,
        *,
        name: str,
        source_type: IncomeSourceType,
        description: str = "",
    ) -> IncomeSource:
        """Create an income source such as employment or freelance work."""
        source = IncomeSource(
            name=name,
            source_type=source_type,
            description=description,
        )

        with self._atomic_operation():
            return self._sources.create(source)

    def get_source(self, source_id: str) -> IncomeSource:
        source = self._sources.get_by_id(source_id)

        if source is None:
            raise RecordNotFoundError(f"Income source not found: {source_id}")

        return source

    def list_sources(
        self,
        *,
        include_inactive: bool = False,
    ) -> list[IncomeSource]:
        return self._sources.list_all(include_inactive=include_inactive)

    def update_source(self, source: IncomeSource) -> IncomeSource:
        with self._atomic_operation():
            return self._sources.update(source)

    # ---------------------------------------------------------
    # Income schedules
    # ---------------------------------------------------------

    def create_schedule(
        self,
        *,
        income_source_id: str,
        name: str,
        frequency: IncomeFrequency,
        expected_amount: Money,
        category_id: str,
        receiving_account_id: str,
        start_date: date,
        interval_count: int = 1,
        end_date: date | None = None,
    ) -> IncomeSchedule:
        """Create a recurring or one-time expected income schedule."""
        if not isinstance(expected_amount, Money):
            raise TypeError("expected_amount must be a Money instance")

        if not isinstance(start_date, date) or isinstance(start_date, datetime):
            raise TypeError("start_date must be a date")

        if end_date is not None and (
            not isinstance(end_date, date) or isinstance(end_date, datetime)
        ):
            raise TypeError("end_date must be a date or None")

        source = self.get_source(income_source_id)

        if not source.is_active:
            raise ValueError("Cannot create a schedule for an inactive income source")

        schedule = IncomeSchedule(
            income_source_id=income_source_id,
            name=name,
            frequency=frequency,
            expected_amount=expected_amount.minor_units,
            currency=expected_amount.currency,
            category_id=category_id,
            receiving_account_id=receiving_account_id,
            start_date=start_date,
            interval_count=interval_count,
            end_date=end_date,
        )

        with self._atomic_operation():
            return self._schedules.create(schedule)

    def get_schedule(self, schedule_id: str) -> IncomeSchedule:
        schedule = self._schedules.get_by_id(schedule_id)

        if schedule is None:
            raise RecordNotFoundError(f"Income schedule not found: {schedule_id}")

        return schedule

    def list_schedules(
        self,
        *,
        income_source_id: str | None = None,
        include_inactive: bool = False,
    ) -> list[IncomeSchedule]:
        return self._schedules.list_all(
            income_source_id=income_source_id,
            include_inactive=include_inactive,
        )

    def update_schedule(self, schedule: IncomeSchedule) -> IncomeSchedule:
        if not isinstance(schedule, IncomeSchedule):
            raise TypeError("schedule must be an IncomeSchedule instance")

        if schedule.is_active:
            source = self.get_source(schedule.income_source_id)

            if not source.is_active:
                raise ValueError("An active schedule requires an active income source")

        with self._atomic_operation():
            return self._schedules.update(schedule)

    # ---------------------------------------------------------
    # Expected income occurrences
    # ---------------------------------------------------------

    def generate_occurrences(
        self,
        schedule_id: str,
        *,
        through_date: date,
        from_date: date | None = None,
    ) -> list[IncomeOccurrence]:
        """Generate missing expected occurrences for a schedule."""
        if not isinstance(through_date, date) or isinstance(through_date, datetime):
            raise TypeError("through_date must be a date")

        if from_date is not None and (
            not isinstance(from_date, date) or isinstance(from_date, datetime)
        ):
            raise TypeError("from_date must be a date or None")

        # Raise a clear error if the schedule does not exist.
        self.get_schedule(schedule_id)

        with self._atomic_operation():
            return self._occurrences.generate_for_schedule(
                schedule_id,
                through_date=through_date,
                from_date=from_date,
            )

    # ---------------------------------------------------------
    # Actual income payments
    # ---------------------------------------------------------

    def record_payment(
        self,
        occurrence_id: str,
        *,
        amount: Money,
        payment_date: date,
        description: str = "",
    ) -> Transaction:
        """Record one actual income payment for an expected occurrence."""

        if not isinstance(amount, Money):
            raise TypeError("amount must be a Money instance")

        if amount.minor_units <= 0:
            raise ValueError("Payment amount must be greater than zero")

        if not isinstance(payment_date, date) or isinstance(payment_date, datetime):
            raise TypeError("payment_date must be a date")

        if not isinstance(description, str):
            raise TypeError("description must be a string")

        with self._atomic_operation():
            occurrence = self._occurrences.get_by_id(occurrence_id)

            if occurrence is None:
                raise RecordNotFoundError(
                    f"Income occurrence not found: {occurrence_id}"
                )

            if occurrence.state != IncomeOccurrenceState.OPEN:
                raise ValueError(
                    "Cannot record payment for a skipped or cancelled occurrence"
                )

            schedule = self.get_schedule(occurrence.schedule_id)

            if amount.currency != occurrence.currency:
                raise ValueError("Payment currency must match the occurrence currency")

            existing_payments = (
                self._transactions.list_active_income_payments_for_occurrence(
                    occurrence_id
                )
            )

            if len(existing_payments) > 1:
                raise RuntimeError(
                    "Multiple active payments exist for this occurrence. "
                    "Resolve the transaction history before recording another."
                )

            if existing_payments:
                raise ValueError(
                    "This income occurrence already has an active payment. "
                    "Use the transaction correction workflow instead."
                )

            transaction = Transaction(
                account_id=schedule.receiving_account_id,
                category_id=schedule.category_id,
                transaction_type=TransactionType.INCOME,
                amount=amount.minor_units,
                currency=amount.currency,
                transaction_date=payment_date,
                description=description.strip() or f"Income payment: {schedule.name}",
                income_source_id=schedule.income_source_id,
                income_occurrence_id=occurrence.id,
            )

            return self._finance.record_transaction(transaction)

    def get_payment_status(
        self,
        occurrence_id: str,
        *,
        as_of: date,
    ) -> IncomePaymentStatus:
        """Calculate an occurrence's payment status as of a given date."""

        if not isinstance(as_of, date) or isinstance(as_of, datetime):
            raise TypeError("as_of must be a date")

        occurrence = self._occurrences.get_by_id(occurrence_id)

        if occurrence is None:
            raise RecordNotFoundError(f"Income occurrence not found: {occurrence_id}")

        payments = self._transactions.list_active_income_payments_for_occurrence(
            occurrence_id
        )

        if len(payments) > 1:
            raise RuntimeError(
                "Multiple active payments exist for this occurrence. "
                "Payment status cannot be calculated safely."
            )

        received_amount = payments[0].amount if payments else 0

        return occurrence.payment_status(
            received_amount,
            as_of=as_of,
        )
