"""Repositories for debts, interest-rate history and repayment instalments."""

import sqlite3
from datetime import date, datetime

from localfin.core.models.debt import (
    Debt,
    DebtInstalment,
    DebtInstalmentState,
    DebtRateChange,
    DebtStatus,
    DebtType,
    InterestType,
)
from localfin.db.repositories.errors import RecordNotFoundError


def _validate_date(value: date, field_name: str) -> None:
    if not isinstance(value, date) or isinstance(value, datetime):
        raise TypeError(f"{field_name} must be a date")


class DebtRepository:
    """Persistence operations for debt accounts."""

    def __init__(self, connection: sqlite3.Connection) -> None:
        self._connection = connection

    def create(self, debt: Debt) -> Debt:
        if not isinstance(debt, Debt):
            raise TypeError("debt must be a Debt instance")

        if debt.created_at is None:
            raise ValueError("debt.created_at must be set")

        self._connection.execute(
            """
            INSERT INTO debts (
                id,
                name,
                lender,
                debt_type,
                original_principal,
                opening_balance,
                currency,
                interest_type,
                annual_interest_rate_bps,
                start_date,
                maturity_date,
                default_account_id,
                interest_category_id,
                status,
                notes,
                created_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                debt.id,
                debt.name,
                debt.lender,
                debt.debt_type.value,
                debt.original_principal,
                debt.opening_balance,
                debt.currency,
                debt.interest_type.value,
                debt.annual_interest_rate_bps,
                debt.start_date.isoformat(),
                (
                    debt.maturity_date.isoformat()
                    if debt.maturity_date is not None
                    else None
                ),
                debt.default_account_id,
                debt.interest_category_id,
                debt.status.value,
                debt.notes,
                debt.created_at.isoformat(),
            ),
        )

        return debt

    def get_by_id(self, debt_id: str) -> Debt | None:
        row = self._connection.execute(
            "SELECT * FROM debts WHERE id = ?",
            (debt_id,),
        ).fetchone()

        return self._to_model(row) if row else None

    def list_all(
        self,
        *,
        status: DebtStatus | None = None,
        debt_type: DebtType | None = None,
        currency: str | None = None,
    ) -> list[Debt]:
        if status is not None and not isinstance(status, DebtStatus):
            raise TypeError("status must be a DebtStatus or None")

        if debt_type is not None and not isinstance(debt_type, DebtType):
            raise TypeError("debt_type must be a DebtType or None")

        if currency is not None and (
            not isinstance(currency, str) or not currency.strip()
        ):
            raise ValueError("currency must be a non-empty string or None")

        conditions: list[str] = []
        parameters: list[str] = []

        if status is not None:
            conditions.append("status = ?")
            parameters.append(status.value)

        if debt_type is not None:
            conditions.append("debt_type = ?")
            parameters.append(debt_type.value)

        if currency is not None:
            conditions.append("currency = ?")
            parameters.append(currency)

        query = "SELECT * FROM debts"

        if conditions:
            query += " WHERE " + " AND ".join(conditions)

        query += " ORDER BY start_date, name COLLATE NOCASE, id"

        rows = self._connection.execute(query, parameters).fetchall()
        return [self._to_model(row) for row in rows]

    def update(self, debt: Debt) -> Debt:
        if not isinstance(debt, Debt):
            raise TypeError("debt must be a Debt instance")

        existing = self.get_by_id(debt.id)

        if existing is None:
            raise RecordNotFoundError(f"Debt not found: {debt.id}")

        locked_changed = (
            existing.currency != debt.currency
            or existing.original_principal != debt.original_principal
            or existing.opening_balance != debt.opening_balance
            or existing.start_date != debt.start_date
        )

        if locked_changed:
            has_history = self._connection.execute(
                """
                SELECT EXISTS (
                    SELECT 1
                    FROM transactions
                    WHERE debt_id = ?
                )
                OR EXISTS (
                    SELECT 1
                    FROM debt_instalments
                    WHERE debt_id = ?
                )
                """,
                (debt.id, debt.id),
            ).fetchone()[0]

            if has_history:
                raise ValueError(
                    "Cannot change a debt's currency, original principal, "
                    "opening balance or start date after instalments or "
                    "transactions exist."
                )

        self._connection.execute(
            """
            UPDATE debts
            SET
                name = ?,
                lender = ?,
                debt_type = ?,
                original_principal = ?,
                opening_balance = ?,
                currency = ?,
                interest_type = ?,
                annual_interest_rate_bps = ?,
                start_date = ?,
                maturity_date = ?,
                default_account_id = ?,
                interest_category_id = ?,
                status = ?,
                notes = ?
            WHERE id = ?
            """,
            (
                debt.name,
                debt.lender,
                debt.debt_type.value,
                debt.original_principal,
                debt.opening_balance,
                debt.currency,
                debt.interest_type.value,
                debt.annual_interest_rate_bps,
                debt.start_date.isoformat(),
                (
                    debt.maturity_date.isoformat()
                    if debt.maturity_date is not None
                    else None
                ),
                debt.default_account_id,
                debt.interest_category_id,
                debt.status.value,
                debt.notes,
                debt.id,
            ),
        )

        updated = self.get_by_id(debt.id)
        if updated is None:
            raise RuntimeError("Debt disappeared during update")
        return updated

    @staticmethod
    def _to_model(row: sqlite3.Row) -> Debt:
        return Debt(
            id=row["id"],
            name=row["name"],
            lender=row["lender"],
            debt_type=DebtType(row["debt_type"]),
            original_principal=row["original_principal"],
            opening_balance=row["opening_balance"],
            currency=row["currency"],
            interest_type=InterestType(row["interest_type"]),
            annual_interest_rate_bps=row["annual_interest_rate_bps"],
            start_date=date.fromisoformat(row["start_date"]),
            maturity_date=(
                date.fromisoformat(row["maturity_date"])
                if row["maturity_date"] is not None
                else None
            ),
            default_account_id=row["default_account_id"],
            interest_category_id=row["interest_category_id"],
            status=DebtStatus(row["status"]),
            notes=row["notes"],
            created_at=datetime.fromisoformat(row["created_at"]),
        )


class DebtRateHistoryRepository:
    """Append-only persistence for variable/historical interest rates."""

    def __init__(self, connection: sqlite3.Connection) -> None:
        self._connection = connection

    def record(self, rate_change: DebtRateChange) -> DebtRateChange:
        if not isinstance(rate_change, DebtRateChange):
            raise TypeError("rate_change must be a DebtRateChange instance")

        if rate_change.created_at is None:
            raise ValueError("rate_change.created_at must be set")

        self._connection.execute(
            """
            INSERT INTO debt_rate_history (
                id,
                debt_id,
                effective_date,
                annual_interest_rate_bps,
                notes,
                created_at
            )
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                rate_change.id,
                rate_change.debt_id,
                rate_change.effective_date.isoformat(),
                rate_change.annual_interest_rate_bps,
                rate_change.notes,
                rate_change.created_at.isoformat(),
            ),
        )

        return rate_change

    def list_for_debt(self, debt_id: str) -> list[DebtRateChange]:
        if not isinstance(debt_id, str) or not debt_id.strip():
            raise ValueError("debt_id cannot be empty")

        rows = self._connection.execute(
            """
            SELECT *
            FROM debt_rate_history
            WHERE debt_id = ?
            ORDER BY effective_date ASC, created_at ASC, id ASC
            """,
            (debt_id,),
        ).fetchall()

        return [self._to_model(row) for row in rows]

    def get_rate_as_of(
        self,
        debt_id: str,
        *,
        as_of: date,
    ) -> DebtRateChange | None:
        _validate_date(as_of, "as_of")

        row = self._connection.execute(
            """
            SELECT *
            FROM debt_rate_history
            WHERE debt_id = ?
              AND effective_date <= ?
            ORDER BY effective_date DESC, created_at DESC, id DESC
            LIMIT 1
            """,
            (debt_id, as_of.isoformat()),
        ).fetchone()

        return self._to_model(row) if row else None

    @staticmethod
    def _to_model(row: sqlite3.Row) -> DebtRateChange:
        return DebtRateChange(
            id=row["id"],
            debt_id=row["debt_id"],
            effective_date=date.fromisoformat(row["effective_date"]),
            annual_interest_rate_bps=row["annual_interest_rate_bps"],
            notes=row["notes"],
            created_at=datetime.fromisoformat(row["created_at"]),
        )


class DebtInstalmentRepository:
    """Persistence for flexible repayment schedule instalments."""

    def __init__(self, connection: sqlite3.Connection) -> None:
        self._connection = connection

    def create(self, instalment: DebtInstalment) -> DebtInstalment:
        if not isinstance(instalment, DebtInstalment):
            raise TypeError("instalment must be a DebtInstalment instance")

        if instalment.created_at is None:
            raise ValueError("instalment.created_at must be set")

        self._connection.execute(
            """
            INSERT INTO debt_instalments (
                id,
                debt_id,
                due_date,
                principal_due,
                interest_due,
                currency,
                state,
                created_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                instalment.id,
                instalment.debt_id,
                instalment.due_date.isoformat(),
                instalment.principal_due,
                instalment.interest_due,
                instalment.currency,
                instalment.state.value,
                instalment.created_at.isoformat(),
            ),
        )

        return instalment

    def get_by_id(self, instalment_id: str) -> DebtInstalment | None:
        row = self._connection.execute(
            "SELECT * FROM debt_instalments WHERE id = ?",
            (instalment_id,),
        ).fetchone()

        return self._to_model(row) if row else None

    def get_by_debt_and_date(
        self,
        debt_id: str,
        due_date: date,
    ) -> DebtInstalment | None:
        _validate_date(due_date, "due_date")

        row = self._connection.execute(
            """
            SELECT *
            FROM debt_instalments
            WHERE debt_id = ?
              AND due_date = ?
            """,
            (debt_id, due_date.isoformat()),
        ).fetchone()

        return self._to_model(row) if row else None

    def list_for_debt(
        self,
        debt_id: str,
        *,
        from_date: date | None = None,
        through_date: date | None = None,
        state: DebtInstalmentState | None = None,
    ) -> list[DebtInstalment]:
        if not isinstance(debt_id, str) or not debt_id.strip():
            raise ValueError("debt_id cannot be empty")

        return self._list_instalments(
            debt_id=debt_id,
            from_date=from_date,
            through_date=through_date,
            state=state,
        )

    def list_all(
        self,
        *,
        from_date: date | None = None,
        through_date: date | None = None,
        state: DebtInstalmentState | None = None,
    ) -> list[DebtInstalment]:
        return self._list_instalments(
            debt_id=None,
            from_date=from_date,
            through_date=through_date,
            state=state,
        )

    def _list_instalments(
        self,
        *,
        debt_id: str | None,
        from_date: date | None,
        through_date: date | None,
        state: DebtInstalmentState | None,
    ) -> list[DebtInstalment]:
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

        if state is not None and not isinstance(state, DebtInstalmentState):
            raise TypeError("state must be a DebtInstalmentState or None")

        conditions: list[str] = []
        parameters: list[str] = []

        if debt_id is not None:
            conditions.append("debt_id = ?")
            parameters.append(debt_id)

        if from_date is not None:
            conditions.append("due_date >= ?")
            parameters.append(from_date.isoformat())

        if through_date is not None:
            conditions.append("due_date <= ?")
            parameters.append(through_date.isoformat())

        if state is not None:
            conditions.append("state = ?")
            parameters.append(state.value)

        query = "SELECT * FROM debt_instalments"

        if conditions:
            query += " WHERE " + " AND ".join(conditions)

        query += " ORDER BY due_date, id"

        rows = self._connection.execute(query, parameters).fetchall()
        return [self._to_model(row) for row in rows]

    def set_state(
        self,
        instalment_id: str,
        state: DebtInstalmentState,
    ) -> DebtInstalment:
        """Waive, cancel or reopen a repayment instalment."""
        if not isinstance(state, DebtInstalmentState):
            raise TypeError("state must be a DebtInstalmentState")

        instalment = self.get_by_id(instalment_id)

        if instalment is None:
            raise RecordNotFoundError(f"Debt instalment not found: {instalment_id}")

        if instalment.state != state:
            has_linked_transactions = self._connection.execute(
                """
                SELECT EXISTS (
                    SELECT 1
                    FROM transactions
                    WHERE debt_instalment_id = ?
                )
                """,
                (instalment_id,),
            ).fetchone()[0]

            if has_linked_transactions:
                raise ValueError(
                    "Cannot change instalment state after repayment "
                    "transactions have been linked."
                )

            self._connection.execute(
                """
                UPDATE debt_instalments
                SET state = ?
                WHERE id = ?
                """,
                (state.value, instalment_id),
            )

        updated = self.get_by_id(instalment_id)
        if updated is None:
            raise RuntimeError("Debt instalment disappeared during update")
        return updated

    @staticmethod
    def _to_model(row: sqlite3.Row) -> DebtInstalment:
        return DebtInstalment(
            id=row["id"],
            debt_id=row["debt_id"],
            due_date=date.fromisoformat(row["due_date"]),
            principal_due=row["principal_due"],
            interest_due=row["interest_due"],
            currency=row["currency"],
            state=DebtInstalmentState(row["state"]),
            created_at=datetime.fromisoformat(row["created_at"]),
        )
