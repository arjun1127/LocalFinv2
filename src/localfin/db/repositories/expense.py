"""Repositories for expense schedules and expected occurrences."""

import sqlite3
from datetime import UTC, date, datetime
from uuid import uuid4

from localfin.core.models.expense import (
    ExpenseFrequency,
    ExpenseOccurrence,
    ExpenseOccurrenceState,
    ExpenseSchedule,
)
from localfin.core.services.recurrence import generate_due_dates
from localfin.db.repositories.errors import RecordNotFoundError


def _validate_date(value: date, field_name: str) -> None:
    if not isinstance(value, date) or isinstance(value, datetime):
        raise TypeError(f"{field_name} must be a date")


class ExpenseScheduleRepository:
    """Persistence operations for expense schedules."""

    def __init__(self, connection: sqlite3.Connection) -> None:
        self._connection = connection

    def create(self, schedule: ExpenseSchedule) -> ExpenseSchedule:
        if not isinstance(schedule, ExpenseSchedule):
            raise TypeError("schedule must be an ExpenseSchedule instance")

        if schedule.created_at is None:
            raise ValueError("schedule.created_at must be set")

        self._connection.execute(
            """
            INSERT INTO expense_schedules (
                id,
                name,
                frequency,
                interval_count,
                expected_amount,
                currency,
                category_id,
                paying_account_id,
                start_date,
                end_date,
                is_active,
                created_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                schedule.id,
                schedule.name,
                schedule.frequency.value,
                schedule.interval_count,
                schedule.expected_amount,
                schedule.currency,
                schedule.category_id,
                schedule.paying_account_id,
                schedule.start_date.isoformat(),
                (
                    schedule.end_date.isoformat()
                    if schedule.end_date is not None
                    else None
                ),
                int(schedule.is_active),
                schedule.created_at.isoformat(),
            ),
        )

        return schedule

    def get_by_id(self, schedule_id: str) -> ExpenseSchedule | None:
        row = self._connection.execute(
            "SELECT * FROM expense_schedules WHERE id = ?",
            (schedule_id,),
        ).fetchone()

        return self._to_model(row) if row else None

    def list_all(
        self,
        *,
        category_id: str | None = None,
        paying_account_id: str | None = None,
        include_inactive: bool = True,
    ) -> list[ExpenseSchedule]:
        conditions: list[str] = []
        parameters: list[str] = []

        if category_id is not None:
            if not isinstance(category_id, str) or not category_id.strip():
                raise ValueError("category_id cannot be empty")

            conditions.append("category_id = ?")
            parameters.append(category_id)

        if paying_account_id is not None:
            if not isinstance(paying_account_id, str) or not paying_account_id.strip():
                raise ValueError("paying_account_id cannot be empty")

            conditions.append("paying_account_id = ?")
            parameters.append(paying_account_id)

        if not isinstance(include_inactive, bool):
            raise TypeError("include_inactive must be a boolean")

        if not include_inactive:
            conditions.append("is_active = 1")

        query = "SELECT * FROM expense_schedules"

        if conditions:
            query += " WHERE " + " AND ".join(conditions)

        query += " ORDER BY start_date, name COLLATE NOCASE, id"

        rows = self._connection.execute(query, parameters).fetchall()
        return [self._to_model(row) for row in rows]

    def update(self, schedule: ExpenseSchedule) -> ExpenseSchedule:
        if not isinstance(schedule, ExpenseSchedule):
            raise TypeError("schedule must be an ExpenseSchedule instance")

        existing = self.get_by_id(schedule.id)

        if existing is None:
            raise RecordNotFoundError(f"Expense schedule not found: {schedule.id}")

        references_changed = (
            existing.category_id != schedule.category_id
            or existing.paying_account_id != schedule.paying_account_id
            or existing.currency != schedule.currency
        )

        if references_changed:
            has_occurrences = self._connection.execute(
                """
                SELECT EXISTS (
                    SELECT 1
                    FROM expense_occurrences
                    WHERE schedule_id = ?
                )
                """,
                (schedule.id,),
            ).fetchone()[0]

            if has_occurrences:
                raise ValueError(
                    "Cannot change an expense schedule's category, "
                    "paying account or currency after occurrences exist. "
                    "Create a new schedule instead."
                )

        self._connection.execute(
            """
            UPDATE expense_schedules
            SET
                name = ?,
                frequency = ?,
                interval_count = ?,
                expected_amount = ?,
                currency = ?,
                category_id = ?,
                paying_account_id = ?,
                start_date = ?,
                end_date = ?,
                is_active = ?
            WHERE id = ?
            """,
            (
                schedule.name,
                schedule.frequency.value,
                schedule.interval_count,
                schedule.expected_amount,
                schedule.currency,
                schedule.category_id,
                schedule.paying_account_id,
                schedule.start_date.isoformat(),
                (
                    schedule.end_date.isoformat()
                    if schedule.end_date is not None
                    else None
                ),
                int(schedule.is_active),
                schedule.id,
            ),
        )

        updated = self.get_by_id(schedule.id)
        if updated is None:
            raise RuntimeError("Expense schedule disappeared during update")
        return updated

    @staticmethod
    def _to_model(row: sqlite3.Row) -> ExpenseSchedule:
        return ExpenseSchedule(
            id=row["id"],
            name=row["name"],
            frequency=ExpenseFrequency(row["frequency"]),
            interval_count=row["interval_count"],
            expected_amount=row["expected_amount"],
            currency=row["currency"],
            category_id=row["category_id"],
            paying_account_id=row["paying_account_id"],
            start_date=date.fromisoformat(row["start_date"]),
            end_date=(
                date.fromisoformat(row["end_date"])
                if row["end_date"] is not None
                else None
            ),
            is_active=bool(row["is_active"]),
            created_at=datetime.fromisoformat(row["created_at"]),
        )


class ExpenseOccurrenceRepository:
    """Persistence and generation of expected expense occurrences."""

    def __init__(self, connection: sqlite3.Connection) -> None:
        self._connection = connection
        self._schedules = ExpenseScheduleRepository(connection)

    def get_by_id(self, occurrence_id: str) -> ExpenseOccurrence | None:
        row = self._connection.execute(
            "SELECT * FROM expense_occurrences WHERE id = ?",
            (occurrence_id,),
        ).fetchone()

        return self._to_model(row) if row else None

    def get_by_schedule_and_date(
        self,
        schedule_id: str,
        due_date: date,
    ) -> ExpenseOccurrence | None:
        _validate_date(due_date, "due_date")

        row = self._connection.execute(
            """
            SELECT *
            FROM expense_occurrences
            WHERE schedule_id = ?
              AND due_date = ?
            """,
            (schedule_id, due_date.isoformat()),
        ).fetchone()

        return self._to_model(row) if row else None

    def list_for_schedule(
        self,
        schedule_id: str,
        *,
        from_date: date | None = None,
        through_date: date | None = None,
        state: ExpenseOccurrenceState | None = None,
    ) -> list[ExpenseOccurrence]:
        if not isinstance(schedule_id, str) or not schedule_id.strip():
            raise ValueError("schedule_id cannot be empty")

        return self._list_occurrences(
            schedule_id=schedule_id,
            from_date=from_date,
            through_date=through_date,
            state=state,
        )

    def list_all(
        self,
        *,
        from_date: date | None = None,
        through_date: date | None = None,
        state: ExpenseOccurrenceState | None = None,
    ) -> list[ExpenseOccurrence]:
        return self._list_occurrences(
            schedule_id=None,
            from_date=from_date,
            through_date=through_date,
            state=state,
        )

    def _list_occurrences(
        self,
        *,
        schedule_id: str | None,
        from_date: date | None,
        through_date: date | None,
        state: ExpenseOccurrenceState | None,
    ) -> list[ExpenseOccurrence]:
        if from_date is not None:
            _validate_date(from_date, "from_date")

        if through_date is not None:
            _validate_date(through_date, "through_date")

        if (
            from_date is not None
            and through_date is not None
            and from_date > through_date
        ):
            raise ValueError("from_date cannot be after through_date")

        if state is not None and not isinstance(state, ExpenseOccurrenceState):
            raise TypeError("state must be an ExpenseOccurrenceState or None")

        conditions: list[str] = []
        parameters: list[str] = []

        if schedule_id is not None:
            conditions.append("schedule_id = ?")
            parameters.append(schedule_id)

        if from_date is not None:
            conditions.append("due_date >= ?")
            parameters.append(from_date.isoformat())

        if through_date is not None:
            conditions.append("due_date <= ?")
            parameters.append(through_date.isoformat())

        if state is not None:
            conditions.append("state = ?")
            parameters.append(state.value)

        query = "SELECT * FROM expense_occurrences"

        if conditions:
            query += " WHERE " + " AND ".join(conditions)

        query += " ORDER BY due_date, id"

        rows = self._connection.execute(query, parameters).fetchall()
        return [self._to_model(row) for row in rows]

    def generate_for_schedule(
        self,
        schedule_id: str,
        *,
        through_date: date,
        from_date: date | None = None,
    ) -> list[ExpenseOccurrence]:
        """Generate missing occurrences without overwriting existing ones.

        The caller owns the database transaction. A savepoint keeps this
        batch atomic even when the caller catches an exception.
        """
        _validate_date(through_date, "through_date")

        if from_date is not None:
            _validate_date(from_date, "from_date")

            if from_date > through_date:
                raise ValueError("from_date cannot be after through_date")

        schedule = self._schedules.get_by_id(schedule_id)

        if schedule is None:
            raise RecordNotFoundError(f"Expense schedule not found: {schedule_id}")

        due_dates = generate_due_dates(
            schedule,
            from_date=from_date,
            through_date=through_date,
        )

        savepoint = f"expense_generation_{uuid4().hex}"
        self._connection.execute(f"SAVEPOINT {savepoint}")

        try:
            for due_date in due_dates:
                existing = self.get_by_schedule_and_date(schedule.id, due_date)

                # Do not overwrite existing expectation snapshots.
                if existing is not None:
                    continue

                self._connection.execute(
                    """
                    INSERT INTO expense_occurrences (
                        id,
                        schedule_id,
                        due_date,
                        expected_amount,
                        currency,
                        state,
                        created_at
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        str(uuid4()),
                        schedule.id,
                        due_date.isoformat(),
                        schedule.expected_amount,
                        schedule.currency,
                        ExpenseOccurrenceState.OPEN.value,
                        datetime.now(UTC).isoformat(),
                    ),
                )

            self._connection.execute(f"RELEASE SAVEPOINT {savepoint}")

        except BaseException:
            self._connection.execute(f"ROLLBACK TO SAVEPOINT {savepoint}")
            self._connection.execute(f"RELEASE SAVEPOINT {savepoint}")
            raise

        return [
            occurrence
            for due_date in due_dates
            if (
                occurrence := self.get_by_schedule_and_date(
                    schedule.id,
                    due_date,
                )
            )
            is not None
        ]

    def set_state(
        self,
        occurrence_id: str,
        state: ExpenseOccurrenceState,
    ) -> ExpenseOccurrence:
        """Skip, cancel or reopen an expected expense occurrence."""
        if not isinstance(state, ExpenseOccurrenceState):
            raise TypeError("state must be an ExpenseOccurrenceState")

        occurrence = self.get_by_id(occurrence_id)

        if occurrence is None:
            raise RecordNotFoundError(f"Expense occurrence not found: {occurrence_id}")

        if occurrence.state != state:
            has_linked_transactions = self._connection.execute(
                """
                SELECT EXISTS (
                    SELECT 1
                    FROM transactions
                    WHERE expense_occurrence_id = ?
                )
                """,
                (occurrence_id,),
            ).fetchone()[0]

            if has_linked_transactions:
                raise ValueError(
                    "Cannot change occurrence state after actual "
                    "expense transactions have been linked."
                )

            self._connection.execute(
                """
                UPDATE expense_occurrences
                SET state = ?
                WHERE id = ?
                """,
                (state.value, occurrence_id),
            )

        updated = self.get_by_id(occurrence_id)

        if updated is None:
            raise RuntimeError("Expense occurrence disappeared during update")

        return updated

    @staticmethod
    def _to_model(row: sqlite3.Row) -> ExpenseOccurrence:
        return ExpenseOccurrence(
            id=row["id"],
            schedule_id=row["schedule_id"],
            due_date=date.fromisoformat(row["due_date"]),
            expected_amount=row["expected_amount"],
            currency=row["currency"],
            state=ExpenseOccurrenceState(row["state"]),
            created_at=datetime.fromisoformat(row["created_at"]),
        )
