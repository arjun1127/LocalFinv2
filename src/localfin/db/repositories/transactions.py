import sqlite3
from datetime import date, datetime

from localfin.core.models.category import CategoryType
from localfin.core.models.transaction import Transaction, TransactionType
from localfin.db.repositories.errors import RecordNotFoundError


class TransactionRepository:
    """Database operations for financial transactions."""

    def __init__(self, connection: sqlite3.Connection) -> None:
        self._connection = connection

    def create(self, transaction: Transaction) -> Transaction:
        if not isinstance(transaction, Transaction):
            raise TypeError("transaction must be a Transaction instance")

        self._validate_references(transaction)

        if transaction.created_at is None:
            raise ValueError("Transaction must have a creation timestamp")

        self._connection.execute(
            """
            INSERT INTO transactions (
                id,
                account_id,
                category_id,
                transaction_type,
                amount,
                currency,
                description,
                transaction_date,
                created_at,
                destination_account_id
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                transaction.id,
                transaction.account_id,
                transaction.category_id,
                transaction.transaction_type.value,
                transaction.amount,
                transaction.currency,
                transaction.description,
                transaction.transaction_date.isoformat(),
                transaction.created_at.isoformat(),
                transaction.destination_account_id,
            ),
        )

        return transaction

    def get_by_id(self, transaction_id: str) -> Transaction | None:
        row = self._connection.execute(
            "SELECT * FROM transactions WHERE id = ?",
            (transaction_id,),
        ).fetchone()

        return self._to_model(row) if row else None

    def list_all(
        self,
        *,
        account_id: str | None = None,
        category_id: str | None = None,
        transaction_type: TransactionType | None = None,
        start_date: date | None = None,
        end_date: date | None = None,
        limit: int = 100,
        offset: int = 0,
    ) -> list[Transaction]:
        """Return transactions matching the supplied filters.

        Account filtering includes transfers where the account is either
        the source or destination.
        """

        if account_id is not None and (
            not isinstance(account_id, str) or not account_id.strip()
        ):
            raise ValueError("account_id must be a non-empty string")

        if category_id is not None and (
            not isinstance(category_id, str) or not category_id.strip()
        ):
            raise ValueError("category_id must be a non-empty string")

        if transaction_type is not None and not isinstance(
            transaction_type, TransactionType
        ):
            raise TypeError("transaction_type must be a TransactionType or None")

        self._validate_date_filter(start_date, "start_date")
        self._validate_date_filter(end_date, "end_date")

        if start_date is not None and end_date is not None and start_date > end_date:
            raise ValueError("start_date cannot be after end_date")

        if isinstance(limit, bool) or not isinstance(limit, int):
            raise TypeError("limit must be an integer")

        if limit <= 0:
            raise ValueError("limit must be greater than zero")

        if isinstance(offset, bool) or not isinstance(offset, int):
            raise TypeError("offset must be an integer")

        if offset < 0:
            raise ValueError("offset cannot be negative")

        conditions: list[str] = []
        parameters: list[str | int] = []

        if account_id is not None:
            conditions.append("(account_id = ? OR destination_account_id = ?)")
            parameters.extend([account_id, account_id])

        if category_id is not None:
            conditions.append("category_id = ?")
            parameters.append(category_id)

        if transaction_type is not None:
            conditions.append("transaction_type = ?")
            parameters.append(transaction_type.value)

        if start_date is not None:
            conditions.append("transaction_date >= ?")
            parameters.append(start_date.isoformat())

        if end_date is not None:
            conditions.append("transaction_date <= ?")
            parameters.append(end_date.isoformat())

        query = "SELECT * FROM transactions"

        if conditions:
            query += " WHERE " + " AND ".join(conditions)

        query += """
            ORDER BY transaction_date DESC, created_at DESC, id DESC
            LIMIT ? OFFSET ?
        """

        parameters.extend([limit, offset])

        rows = self._connection.execute(
            query,
            parameters,
        ).fetchall()

        return [self._to_model(row) for row in rows]

    def update(self, transaction: Transaction) -> Transaction:
        if not isinstance(transaction, Transaction):
            raise TypeError("transaction must be a Transaction instance")

        existing = self.get_by_id(transaction.id)

        if existing is None:
            raise RecordNotFoundError(f"Transaction not found: {transaction.id}")

        self._validate_references(transaction)

        if transaction.created_at is None:
            raise ValueError("Transaction must have a creation timestamp")

        self._connection.execute(
            """
            UPDATE transactions
            SET
                account_id = ?,
                category_id = ?,
                transaction_type = ?,
                amount = ?,
                currency = ?,
                description = ?,
                transaction_date = ?,
                destination_account_id = ?
            WHERE id = ?
            """,
            (
                transaction.account_id,
                transaction.category_id,
                transaction.transaction_type.value,
                transaction.amount,
                transaction.currency,
                transaction.description,
                transaction.transaction_date.isoformat(),
                transaction.destination_account_id,
                transaction.id,
            ),
        )

        # Reload so the returned object reflects the persisted creation timestamp.
        updated = self.get_by_id(transaction.id)

        if updated is None:
            raise RuntimeError("Transaction disappeared during update")

        return updated

    def _validate_references(self, transaction: Transaction) -> None:
        source = self._connection.execute(
            "SELECT currency FROM accounts WHERE id = ?",
            (transaction.account_id,),
        ).fetchone()

        if source is None:
            raise RecordNotFoundError(
                f"Source account not found: {transaction.account_id}"
            )

        if source["currency"] != transaction.currency:
            raise ValueError(
                "Transaction currency must match the source account currency"
            )

        if transaction.category_id is not None:
            category = self._connection.execute(
                """
                SELECT category_type
                FROM categories
                WHERE id = ?
                """,
                (transaction.category_id,),
            ).fetchone()

            if category is None:
                raise RecordNotFoundError(
                    f"Category not found: {transaction.category_id}"
                )

            expected_type = (
                CategoryType.INCOME
                if transaction.transaction_type == TransactionType.INCOME
                else CategoryType.EXPENSE
            )

            if transaction.transaction_type == TransactionType.TRANSFER:
                raise ValueError("Transfers cannot have a category")

            if category["category_type"] != expected_type.value:
                raise ValueError(
                    f"{transaction.transaction_type.value} transactions "
                    f"require a {expected_type.value} category"
                )

        if transaction.transaction_type == TransactionType.TRANSFER:
            destination = self._connection.execute(
                "SELECT currency FROM accounts WHERE id = ?",
                (transaction.destination_account_id,),
            ).fetchone()

            if destination is None:
                raise RecordNotFoundError(
                    "Destination account not found: "
                    f"{transaction.destination_account_id}"
                )

            if destination["currency"] != transaction.currency:
                raise ValueError("Cross-currency transfers are not supported yet")

    @staticmethod
    def _validate_date_filter(value: date | None, field_name: str) -> None:
        if value is not None and (
            not isinstance(value, date) or isinstance(value, datetime)
        ):
            raise TypeError(f"{field_name} must be a date or None")

    @staticmethod
    def _to_model(row: sqlite3.Row) -> Transaction:
        return Transaction(
            id=row["id"],
            account_id=row["account_id"],
            category_id=row["category_id"],
            transaction_type=TransactionType(row["transaction_type"]),
            amount=row["amount"],
            currency=row["currency"],
            description=row["description"],
            transaction_date=date.fromisoformat(row["transaction_date"]),
            created_at=datetime.fromisoformat(row["created_at"]),
            destination_account_id=row["destination_account_id"],
        )
