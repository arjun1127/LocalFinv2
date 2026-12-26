import sqlite3
from datetime import datetime

from localfin.core.models.account import Account, AccountType
from localfin.db.repositories.errors import RecordNotFoundError


class AccountRepository:
    """Database operations for financial accounts."""

    def __init__(self, connection: sqlite3.Connection) -> None:
        self._connection = connection

    def create(self, account: Account) -> Account:
        if not isinstance(account, Account):
            raise TypeError("account must be an Account instance")

        if account.created_at is None:
            raise ValueError("account.created_at must be set")

        self._connection.execute(
            """
            INSERT INTO accounts (
                id,
                name,
                account_type,
                currency,
                opening_balance,
                is_active,
                created_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                account.id,
                account.name,
                account.account_type.value,
                account.currency,
                account.opening_balance,
                int(account.is_active),
                account.created_at.isoformat(),
            ),
        )

        return account

    def get_by_id(self, account_id: str) -> Account | None:
        row = self._connection.execute(
            "SELECT * FROM accounts WHERE id = ?",
            (account_id,),
        ).fetchone()

        return self._to_model(row) if row else None

    def list_all(
        self,
        *,
        include_inactive: bool = True,
    ) -> list[Account]:
        if include_inactive:
            query = """
                SELECT * FROM accounts
                ORDER BY name COLLATE NOCASE, id
            """
            rows = self._connection.execute(query).fetchall()
        else:
            query = """
                SELECT * FROM accounts
                WHERE is_active = 1
                ORDER BY name COLLATE NOCASE, id
            """
            rows = self._connection.execute(query).fetchall()

        return [self._to_model(row) for row in rows]

    def update(self, account: Account) -> Account:
        if not isinstance(account, Account):
            raise TypeError("account must be an Account instance")

        existing = self.get_by_id(account.id)

        if existing is None:
            raise RecordNotFoundError(f"Account not found: {account.id}")

        if (
            existing.currency != account.currency
            or existing.opening_balance != account.opening_balance
        ):
            has_transactions = self._connection.execute(
                """
                SELECT EXISTS (
                    SELECT 1
                    FROM transactions
                    WHERE account_id = ?
                       OR destination_account_id = ?
                )
                """,
                (account.id, account.id),
            ).fetchone()[0]

            if has_transactions:
                raise ValueError(
                    "Cannot change account currency or opening balance "
                    "after transactions have been recorded."
                )

        if existing.currency != account.currency:
            has_schedules = self._connection.execute(
                """
                SELECT EXISTS (
                    SELECT 1
                    FROM income_schedules
                    WHERE receiving_account_id = ?
                )
                OR EXISTS (
                    SELECT 1
                    FROM expense_schedules
                    WHERE paying_account_id = ?
                )
                OR EXISTS (
                    SELECT 1
                    FROM debts
                    WHERE default_account_id = ?
                )
                """,
                (account.id, account.id, account.id),
            ).fetchone()[0]

            if has_schedules:
                raise ValueError(
                    "Cannot change account currency while schedules or debts "
                    "reference this account."
                )

        self._connection.execute(
            """
            UPDATE accounts
            SET
                name = ?,
                account_type = ?,
                currency = ?,
                opening_balance = ?,
                is_active = ?
            WHERE id = ?
            """,
            (
                account.name,
                account.account_type.value,
                account.currency,
                account.opening_balance,
                int(account.is_active),
                account.id,
            ),
        )

        return account

    @staticmethod
    def _to_model(row: sqlite3.Row) -> Account:
        return Account(
            id=row["id"],
            name=row["name"],
            account_type=AccountType(row["account_type"]),
            currency=row["currency"],
            opening_balance=row["opening_balance"],
            is_active=bool(row["is_active"]),
            created_at=datetime.fromisoformat(row["created_at"]),
        )
