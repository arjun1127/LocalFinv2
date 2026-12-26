"""Repositories for income sources, schedules and expected occurrences."""

import sqlite3
from datetime import UTC, date, datetime
from uuid import uuid4

from localfin.core.models.income import (
    IncomeFrequency,
    IncomeOccurrence,
    IncomeOccurrenceState,
    IncomeSchedule,
    IncomeSource,
    IncomeSourceType,
)
from localfin.core.services.recurrence import generate_due_dates
from localfin.db.repositories.errors import RecordNotFoundError


def _validate_date(value: date, field_name: str) -> None:
    if not isinstance(value, date) or isinstance(value, datetime):
        raise TypeError(f"{field_name} must be a date")


class IncomeSourceRepository:
    """Persistence operations for income sources."""

    def __init__(self, connection: sqlite3.Connection) -> None:
        self._connection = connection

    def create(self, source: IncomeSource) -> IncomeSource:
        if not isinstance(source, IncomeSource):
            raise TypeError("source must be an IncomeSource instance")

        if source.created_at is None:
            raise ValueError("source.created_at must be set")

        self._connection.execute(
            """
            INSERT INTO income_sources (
                id,
                name,
                source_type,
                description,
                is_active,
                created_at
            )
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                source.id,
                source.name,
                source.source_type.value,
                source.description,
                int(source.is_active),
                source.created_at.isoformat(),
            ),
        )

        return source

    def get_by_id(self, source_id: str) -> IncomeSource | None:
        row = self._connection.execute(
            "SELECT * FROM income_sources WHERE id = ?",
            (source_id,),
        ).fetchone()

        return self._to_model(row) if row else None

    def list_all(
        self,
        *,
        include_inactive: bool = True,
    ) -> list[IncomeSource]:
        if not isinstance(include_inactive, bool):
            raise TypeError("include_inactive must be a boolean")

        query = "SELECT * FROM income_sources"

        if not include_inactive:
            query += " WHERE is_active = 1"

        query += " ORDER BY name COLLATE NOCASE, id"

        rows = self._connection.execute(query).fetchall()
        return [self._to_model(row) for row in rows]

    def update(self, source: IncomeSource) -> IncomeSource:
        if not isinstance(source, IncomeSource):
            raise TypeError("source must be an IncomeSource instance")

        existing = self.get_by_id(source.id)

        if existing is None:
            raise RecordNotFoundError(f"Income source not found: {source.id}")

        if existing.is_active and not source.is_active:
            active_schedules = self._connection.execute(
                """
                SELECT EXISTS (
                    SELECT 1
                    FROM income_schedules
                    WHERE income_source_id = ?
                      AND is_active = 1
                )
                """,
                (source.id,),
            ).fetchone()[0]

            if active_schedules:
                raise ValueError(
                    "Deactivate the income source's active schedules "
                    "before deactivating the source."
                )

        self._connection.execute(
            """
            UPDATE income_sources
            SET
                name = ?,
                source_type = ?,
                description = ?,
                is_active = ?
            WHERE id = ?
            """,
            (
                source.name,
                source.source_type.value,
                source.description,
                int(source.is_active),
                source.id,
            ),
        )

        updated = self.get_by_id(source.id)
        if updated is None:
            raise RuntimeError("Income source disappeared during update")
        return updated

    @staticmethod
    def _to_model(row: sqlite3.Row) -> IncomeSource:
        return IncomeSource(
            id=row["id"],
            name=row["name"],
            source_type=IncomeSourceType(row["source_type"]),
            description=row["description"],
            is_active=bool(row["is_active"]),
            created_at=datetime.fromisoformat(row["created_at"]),
        )


class IncomeScheduleRepository:
    """Persistence operations for income schedules."""

    def __init__(self, connection: sqlite3.Connection) -> None:
        self._connection = connection

    def create(self, schedule: IncomeSchedule) -> IncomeSchedule:
        if not isinstance(schedule, IncomeSchedule):
            raise TypeError("schedule must be an IncomeSchedule instance")

        if schedule.created_at is None:
            raise ValueError("schedule.created_at must be set")

        self._connection.execute(
            """
            INSERT INTO income_schedules (
                id,
                income_source_id,
                name,
                frequency,
                interval_count,
                expected_amount,
                currency,
                category_id,
                receiving_account_id,
                start_date,
                end_date,
                is_active,
                created_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                schedule.id,
                schedule.income_source_id,
                schedule.name,
                schedule.frequency.value,
                schedule.interval_count,
                schedule.expected_amount,
                schedule.currency,
                schedule.category_id,
                schedule.receiving_account_id,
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

    def get_by_id(self, schedule_id: str) -> IncomeSchedule | None:
        row = self._connection.execute(
            "SELECT * FROM income_schedules WHERE id = ?",
            (schedule_id,),
        ).fetchone()

        return self._to_model(row) if row else None

    def list_all(
        self,
        *,
        income_source_id: str | None = None,
        include_inactive: bool = True,
    ) -> list[IncomeSchedule]:
        conditions: list[str] = []
        parameters: list[str | int] = []

        if income_source_id is not None:
            if not isinstance(income_source_id, str) or not income_source_id.strip():
                raise ValueError("income_source_id cannot be empty")

            conditions.append("income_source_id = ?")
            parameters.append(income_source_id)

        if not isinstance(include_inactive, bool):
            raise TypeError("include_inactive must be a boolean")

        if not include_inactive:
            conditions.append("is_active = 1")

        query = "SELECT * FROM income_schedules"

        if conditions:
            query += " WHERE " + " AND ".join(conditions)

        query += " ORDER BY start_date, name COLLATE NOCASE, id"

        rows = self._connection.execute(
            query,
            parameters,
        ).fetchall()

        return [self._to_model(row) for row in rows]

    def update(self, schedule: IncomeSchedule) -> IncomeSchedule:
        if not isinstance(schedule, IncomeSchedule):
            raise TypeError("schedule must be an IncomeSchedule instance")

        existing = self.get_by_id(schedule.id)

        if existing is None:
            raise RecordNotFoundError(f"Income schedule not found: {schedule.id}")

        references_changed = (
            existing.income_source_id != schedule.income_source_id
            or existing.category_id != schedule.category_id
            or existing.receiving_account_id != schedule.receiving_account_id
            or existing.currency != schedule.currency
        )

        if references_changed:
            has_occurrences = self._connection.execute(
                """
                SELECT EXISTS (
                    SELECT 1
                    FROM income_occurrences
                    WHERE schedule_id = ?
                )
                """,
                (schedule.id,),
            ).fetchone()[0]

            if has_occurrences:
                raise ValueError(
                    "Cannot change an income schedule's source, category, "
                    "receiving account or currency after occurrences exist. "
                    "Create a new schedule instead."
                )

        self._connection.execute(
            """
            UPDATE income_schedules
            SET
                income_source_id = ?,
                name = ?,
                frequency = ?,
                interval_count = ?,
                expected_amount = ?,
                currency = ?,
                category_id = ?,
                receiving_account_id = ?,
                start_date = ?,
                end_date = ?,
                is_active = ?
            WHERE id = ?
            """,
            (
                schedule.income_source_id,
                schedule.name,
                schedule.frequency.value,
                schedule.interval_count,
                schedule.expected_amount,
                schedule.currency,
                schedule.category_id,
                schedule.receiving_account_id,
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
            raise RuntimeError("Income schedule disappeared during update")
        return updated

    @staticmethod
    def _to_model(row: sqlite3.Row) -> IncomeSchedule:
        return IncomeSchedule(
            id=row["id"],
            income_source_id=row["income_source_id"],
            name=row["name"],
            frequency=IncomeFrequency(row["frequency"]),
            interval_count=row["interval_count"],
            expected_amount=row["expected_amount"],
            currency=row["currency"],
            category_id=row["category_id"],
            receiving_account_id=row["receiving_account_id"],
            start_date=date.fromisoformat(row["start_date"]),
            end_date=(
                date.fromisoformat(row["end_date"])
                if row["end_date"] is not None
                else None
            ),
            is_active=bool(row["is_active"]),
            created_at=datetime.fromisoformat(row["created_at"]),
        )


class IncomeOccurrenceRepository:
    """Persistence and generation of expected income occurrences."""

    def __init__(self, connection: sqlite3.Connection) -> None:
        self._connection = connection
        self._schedules = IncomeScheduleRepository(connection)

    def get_by_id(self, occurrence_id: str) -> IncomeOccurrence | None:
        row = self._connection.execute(
            "SELECT * FROM income_occurrences WHERE id = ?",
            (occurrence_id,),
        ).fetchone()

        return self._to_model(row) if row else None

    def get_by_schedule_and_date(
        self,
        schedule_id: str,
        due_date: date,
    ) -> IncomeOccurrence | None:
        _validate_date(due_date, "due_date")

        row = self._connection.execute(
            """
            SELECT *
            FROM income_occurrences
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
        state: IncomeOccurrenceState | None = None,
    ) -> list[IncomeOccurrence]:
        if not isinstance(schedule_id, str) or not schedule_id.strip():
            raise ValueError("schedule_id cannot be empty")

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

        if state is not None and not isinstance(state, IncomeOccurrenceState):
            raise TypeError("state must be an IncomeOccurrenceState or None")

        conditions = ["schedule_id = ?"]
        parameters: list[str] = [schedule_id]

        if from_date is not None:
            conditions.append("due_date >= ?")
            parameters.append(from_date.isoformat())

        if through_date is not None:
            conditions.append("due_date <= ?")
            parameters.append(through_date.isoformat())

        if state is not None:
            conditions.append("state = ?")
            parameters.append(state.value)

        query = (
            "SELECT * FROM income_occurrences WHERE "
            + " AND ".join(conditions)
            + " ORDER BY due_date, id"
        )

        rows = self._connection.execute(
            query,
            parameters,
        ).fetchall()

        return [self._to_model(row) for row in rows]

    def generate_for_schedule(
        self,
        schedule_id: str,
        *,
        through_date: date,
        from_date: date | None = None,
    ) -> list[IncomeOccurrence]:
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
            raise RecordNotFoundError(f"Income schedule not found: {schedule_id}")

        due_dates = generate_due_dates(
            schedule,
            from_date=from_date,
            through_date=through_date,
        )

        savepoint = f"income_generation_{uuid4().hex}"
        self._connection.execute(f"SAVEPOINT {savepoint}")

        try:
            for due_date in due_dates:
                existing = self.get_by_schedule_and_date(
                    schedule.id,
                    due_date,
                )

                # Do not overwrite an existing snapshot. This matters when
                # a schedule's expected amount changes in the future.
                if existing is not None:
                    continue

                self._connection.execute(
                    """
                    INSERT INTO income_occurrences (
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
                        IncomeOccurrenceState.OPEN.value,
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
        state: IncomeOccurrenceState,
    ) -> IncomeOccurrence:
        """Skip, cancel or reopen an expected occurrence."""

        if not isinstance(state, IncomeOccurrenceState):
            raise TypeError("state must be an IncomeOccurrenceState")

        occurrence = self.get_by_id(occurrence_id)

        if occurrence is None:
            raise RecordNotFoundError(f"Income occurrence not found: {occurrence_id}")

        if occurrence.state != state:
            has_linked_transactions = self._connection.execute(
                """
                SELECT EXISTS (
                    SELECT 1
                    FROM transactions
                    WHERE income_occurrence_id = ?
                )
                """,
                (occurrence_id,),
            ).fetchone()[0]

            if has_linked_transactions:
                raise ValueError(
                    "Cannot change occurrence state after actual "
                    "income transactions have been linked."
                )

            self._connection.execute(
                """
                UPDATE income_occurrences
                SET state = ?
                WHERE id = ?
                """,
                (state.value, occurrence_id),
            )

        updated = self.get_by_id(occurrence_id)

        if updated is None:
            raise RuntimeError("Income occurrence disappeared during update")

        return updated

    @staticmethod
    def _to_model(row: sqlite3.Row) -> IncomeOccurrence:
        return IncomeOccurrence(
            id=row["id"],
            schedule_id=row["schedule_id"],
            due_date=date.fromisoformat(row["due_date"]),
            expected_amount=row["expected_amount"],
            currency=row["currency"],
            state=IncomeOccurrenceState(row["state"]),
            created_at=datetime.fromisoformat(row["created_at"]),
        )
