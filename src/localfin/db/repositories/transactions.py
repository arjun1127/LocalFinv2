import json
import sqlite3
from datetime import UTC, date, datetime
from uuid import uuid4

from localfin.core.models.category import CategoryType
from localfin.core.models.transaction import Transaction, TransactionType
from localfin.db.repositories.errors import RecordNotFoundError


class TransactionRepository:
    """Database operations for financial transactions."""

    def __init__(self, connection: sqlite3.Connection) -> None:
        self._connection = connection

    def create(
        self,
        transaction: Transaction,
        *,
        audit_reason: str | None = None,
    ) -> Transaction:
        if not isinstance(transaction, Transaction):
            raise TypeError("transaction must be a Transaction instance")

        self._validate_references(transaction)
        self._validate_lineage(transaction, audit_reason)

        if transaction.created_at is None:
            raise ValueError("Transaction must have a creation timestamp")

        normalized_reason = audit_reason.strip() if audit_reason is not None else None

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
                destination_account_id,
                reversal_of_id,
                corrects_transaction_id,
                income_source_id,
                income_occurrence_id,
                expense_occurrence_id,
                debt_id,
                debt_instalment_id
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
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
                transaction.reversal_of_id,
                transaction.corrects_transaction_id,
                transaction.income_source_id,
                transaction.income_occurrence_id,
                transaction.expense_occurrence_id,
                transaction.debt_id,
                transaction.debt_instalment_id,
            ),
        )

        snapshot_json = self._serialize_snapshot(transaction)
        related_id = transaction.reversal_of_id or transaction.corrects_transaction_id

        self._record_audit_event(
            transaction_id=transaction.id,
            event_type="created",
            related_transaction_id=related_id,
            reason=normalized_reason,
            snapshot_json=snapshot_json,
        )

        if transaction.reversal_of_id is not None:
            self._record_audit_event(
                transaction_id=transaction.reversal_of_id,
                event_type="reversed",
                related_transaction_id=transaction.id,
                reason=normalized_reason,
                snapshot_json=snapshot_json,
            )

        if transaction.corrects_transaction_id is not None:
            self._record_audit_event(
                transaction_id=transaction.corrects_transaction_id,
                event_type="corrected",
                related_transaction_id=transaction.id,
                reason=normalized_reason,
                snapshot_json=snapshot_json,
            )

        return transaction

    def get_by_id(self, transaction_id: str) -> Transaction | None:
        row = self._connection.execute(
            "SELECT * FROM transactions WHERE id = ?",
            (transaction_id,),
        ).fetchone()

        return self._to_model(row) if row else None

    def get_reversal_for(self, transaction_id: str) -> Transaction | None:
        row = self._connection.execute(
            """
            SELECT *
            FROM transactions
            WHERE reversal_of_id = ?
            """,
            (transaction_id,),
        ).fetchone()

        return self._to_model(row) if row else None

    def get_correction_for(self, transaction_id: str) -> Transaction | None:
        row = self._connection.execute(
            """
            SELECT *
            FROM transactions
            WHERE corrects_transaction_id = ?
            """,
            (transaction_id,),
        ).fetchone()

        return self._to_model(row) if row else None

    def list_active_income_payments_for_occurrence(
        self,
        occurrence_id: str,
    ) -> list[Transaction]:
        """Return effective income payments linked to an occurrence.

        A payment is effective when:
        - It is an income transaction.
        - It is not itself a reversal.
        - No transaction reverses it.

        A correction replacement counts as the effective payment.
        The original payment is excluded because it has been reversed.
        """
        if not isinstance(occurrence_id, str) or not occurrence_id.strip():
            raise ValueError("occurrence_id must be a non-empty string")

        rows = self._connection.execute(
            """
            SELECT t.*
            FROM transactions AS t
            WHERE t.income_occurrence_id = ?
              AND t.transaction_type = ?
              AND t.reversal_of_id IS NULL
              AND NOT EXISTS (
                  SELECT 1
                  FROM transactions AS r
                  WHERE r.reversal_of_id = t.id
              )
            ORDER BY t.created_at ASC, t.id ASC
            """,
            (occurrence_id, TransactionType.INCOME.value),
        ).fetchall()

        return [self._to_model(row) for row in rows]

    def list_active_expense_payments_for_occurrence(
        self,
        occurrence_id: str,
    ) -> list[Transaction]:
        """Return effective expense payments linked to an occurrence.

        A payment is effective when:
        - It is an expense transaction.
        - It is not itself a reversal.
        - No transaction reverses it.

        Unlike income, an expense occurrence may have multiple effective
        payments (for example, partial payments or installments).
        """
        if not isinstance(occurrence_id, str) or not occurrence_id.strip():
            raise ValueError("occurrence_id must be a non-empty string")

        rows = self._connection.execute(
            """
            SELECT t.*
            FROM transactions AS t
            WHERE t.expense_occurrence_id = ?
              AND t.transaction_type = ?
              AND t.reversal_of_id IS NULL
              AND NOT EXISTS (
                  SELECT 1
                  FROM transactions AS r
                  WHERE r.reversal_of_id = t.id
              )
            ORDER BY t.created_at ASC, t.id ASC
            """,
            (occurrence_id, TransactionType.EXPENSE.value),
        ).fetchall()

        return [self._to_model(row) for row in rows]

    def list_active_debt_transactions(
        self,
        debt_id: str,
        *,
        as_of: date | None = None,
    ) -> list[Transaction]:
        """Return effective (non-reversed, non-reversal) transactions linked to a debt."""
        if not isinstance(debt_id, str) or not debt_id.strip():
            raise ValueError("debt_id must be a non-empty string")

        self._validate_date_filter(as_of, "as_of")

        query = """
            SELECT t.*
            FROM transactions AS t
            WHERE t.debt_id = ?
              AND t.reversal_of_id IS NULL
              AND NOT EXISTS (
                  SELECT 1
                  FROM transactions AS r
                  WHERE r.reversal_of_id = t.id
              )
        """
        parameters: list[str] = [debt_id]

        if as_of is not None:
            query += " AND t.transaction_date <= ?"
            parameters.append(as_of.isoformat())

        query += " ORDER BY t.transaction_date ASC, t.created_at ASC, t.id ASC"

        rows = self._connection.execute(query, parameters).fetchall()
        return [self._to_model(row) for row in rows]

    def list_active_debt_instalment_payments(
        self,
        instalment_id: str,
    ) -> list[Transaction]:
        """Return effective principal and interest payments linked to an instalment."""
        if not isinstance(instalment_id, str) or not instalment_id.strip():
            raise ValueError("instalment_id must be a non-empty string")

        rows = self._connection.execute(
            """
            SELECT t.*
            FROM transactions AS t
            WHERE t.debt_instalment_id = ?
              AND t.transaction_type IN (?, ?)
              AND t.reversal_of_id IS NULL
              AND NOT EXISTS (
                  SELECT 1
                  FROM transactions AS r
                  WHERE r.reversal_of_id = t.id
              )
            ORDER BY t.transaction_date ASC, t.created_at ASC, t.id ASC
            """,
            (
                instalment_id,
                TransactionType.DEBT_PRINCIPAL_REPAYMENT.value,
                TransactionType.EXPENSE.value,
            ),
        ).fetchall()

        return [self._to_model(row) for row in rows]

    def get_audit_history(self, transaction_id: str) -> list[sqlite3.Row]:
        return self._connection.execute(
            """
            SELECT *
            FROM transaction_audit
            WHERE transaction_id = ?
            ORDER BY created_at ASC, rowid ASC
            """,
            (transaction_id,),
        ).fetchall()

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
        raise ValueError(
            "Posted transactions are immutable. "
            "Use FinanceService.correct_transaction() instead."
        )

    def _validate_lineage(
        self,
        transaction: Transaction,
        audit_reason: str | None,
    ) -> None:
        if audit_reason is not None:
            if not isinstance(audit_reason, str):
                raise TypeError("audit_reason must be a string or None")
            if not audit_reason.strip():
                raise ValueError("audit_reason cannot be empty")

        if transaction.reversal_of_id is not None:
            if audit_reason is None:
                raise ValueError("Reversal transactions require an audit reason")

            original = self.get_by_id(transaction.reversal_of_id)
            if original is None:
                raise RecordNotFoundError(
                    f"Transaction to reverse not found: {transaction.reversal_of_id}"
                )

            if original.reversal_of_id is not None:
                raise ValueError("Cannot reverse a reversal transaction")

            if self.get_reversal_for(original.id) is not None:
                raise ValueError("Transaction has already been reversed")

            original_details = (
                original.account_id,
                original.destination_account_id,
                original.category_id,
                original.transaction_type,
                original.amount,
                original.currency,
                original.income_source_id,
                original.income_occurrence_id,
                original.expense_occurrence_id,
                original.debt_id,
                original.debt_instalment_id,
            )
            reversal_details = (
                transaction.account_id,
                transaction.destination_account_id,
                transaction.category_id,
                transaction.transaction_type,
                transaction.amount,
                transaction.currency,
                transaction.income_source_id,
                transaction.income_occurrence_id,
                transaction.expense_occurrence_id,
                transaction.debt_id,
                transaction.debt_instalment_id,
            )
            if reversal_details != original_details:
                raise ValueError(
                    "Reversal must match the original transaction's financial details"
                )

        if transaction.corrects_transaction_id is not None:
            if audit_reason is None:
                raise ValueError("Correction transactions require an audit reason")

            original = self.get_by_id(transaction.corrects_transaction_id)
            if original is None:
                raise RecordNotFoundError(
                    "Transaction to correct not found: "
                    f"{transaction.corrects_transaction_id}"
                )

            if original.reversal_of_id is not None:
                raise ValueError("Cannot correct a reversal transaction")

            if self.get_reversal_for(original.id) is not None:
                raise ValueError("A reversed transaction cannot be corrected")

            if self.get_correction_for(original.id) is not None:
                raise ValueError("Transaction has already been corrected")

    def _record_audit_event(
        self,
        *,
        transaction_id: str,
        event_type: str,
        related_transaction_id: str | None,
        reason: str | None,
        snapshot_json: str,
    ) -> None:
        self._connection.execute(
            """
            INSERT INTO transaction_audit (
                id,
                transaction_id,
                event_type,
                related_transaction_id,
                reason,
                snapshot_json,
                created_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                str(uuid4()),
                transaction_id,
                event_type,
                related_transaction_id,
                reason,
                snapshot_json,
                datetime.now(UTC).isoformat(),
            ),
        )

    @staticmethod
    def _serialize_snapshot(transaction: Transaction) -> str:
        return json.dumps(
            {
                "id": transaction.id,
                "account_id": transaction.account_id,
                "category_id": transaction.category_id,
                "destination_account_id": transaction.destination_account_id,
                "transaction_type": transaction.transaction_type.value,
                "amount": transaction.amount,
                "currency": transaction.currency,
                "description": transaction.description,
                "transaction_date": transaction.transaction_date.isoformat(),
                "created_at": (
                    transaction.created_at.isoformat()
                    if transaction.created_at is not None
                    else None
                ),
                "reversal_of_id": transaction.reversal_of_id,
                "corrects_transaction_id": transaction.corrects_transaction_id,
                "income_source_id": transaction.income_source_id,
                "income_occurrence_id": transaction.income_occurrence_id,
                "expense_occurrence_id": transaction.expense_occurrence_id,
                "debt_id": transaction.debt_id,
                "debt_instalment_id": transaction.debt_instalment_id,
            },
            sort_keys=True,
        )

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

        if transaction.income_source_id is not None:
            source = self._connection.execute(
                """
                SELECT id
                FROM income_sources
                WHERE id = ?
                """,
                (transaction.income_source_id,),
            ).fetchone()

            if source is None:
                raise RecordNotFoundError(
                    f"Income source not found: {transaction.income_source_id}"
                )

        if transaction.income_occurrence_id is not None:
            occurrence = self._connection.execute(
                """
                SELECT
                    o.currency,
                    s.income_source_id,
                    s.category_id
                FROM income_occurrences AS o
                JOIN income_schedules AS s
                    ON s.id = o.schedule_id
                WHERE o.id = ?
                """,
                (transaction.income_occurrence_id,),
            ).fetchone()

            if occurrence is None:
                raise RecordNotFoundError(
                    f"Income occurrence not found: {transaction.income_occurrence_id}"
                )

            if occurrence["income_source_id"] != transaction.income_source_id:
                raise ValueError(
                    "Income occurrence does not belong to the specified income source"
                )

            if occurrence["currency"] != transaction.currency:
                raise ValueError(
                    "Transaction currency must match the income occurrence currency"
                )

            if occurrence["category_id"] != transaction.category_id:
                raise ValueError(
                    "Transaction category must match the income schedule category"
                )

        if transaction.expense_occurrence_id is not None:
            expense_occurrence = self._connection.execute(
                """
                SELECT
                    o.currency,
                    s.category_id
                FROM expense_occurrences AS o
                JOIN expense_schedules AS s
                    ON s.id = o.schedule_id
                WHERE o.id = ?
                """,
                (transaction.expense_occurrence_id,),
            ).fetchone()

            if expense_occurrence is None:
                raise RecordNotFoundError(
                    f"Expense occurrence not found: {transaction.expense_occurrence_id}"
                )

            if expense_occurrence["currency"] != transaction.currency:
                raise ValueError(
                    "Transaction currency must match the expense occurrence currency"
                )

            if expense_occurrence["category_id"] != transaction.category_id:
                raise ValueError(
                    "Transaction category must match the expense schedule category"
                )

        if transaction.debt_id is not None:
            debt = self._connection.execute(
                """
                SELECT currency
                FROM debts
                WHERE id = ?
                """,
                (transaction.debt_id,),
            ).fetchone()

            if debt is None:
                raise RecordNotFoundError(f"Debt not found: {transaction.debt_id}")

            if debt["currency"] != transaction.currency:
                raise ValueError("Transaction currency must match the debt currency")

            if (
                transaction.transaction_type == TransactionType.EXPENSE
                and transaction.category_id is None
            ):
                raise ValueError("Interest payments require an expense category")

        if transaction.debt_instalment_id is not None:
            instalment = self._connection.execute(
                """
                SELECT debt_id, currency
                FROM debt_instalments
                WHERE id = ?
                """,
                (transaction.debt_instalment_id,),
            ).fetchone()

            if instalment is None:
                raise RecordNotFoundError(
                    f"Debt instalment not found: {transaction.debt_instalment_id}"
                )

            if instalment["debt_id"] != transaction.debt_id:
                raise ValueError(
                    "Debt instalment does not belong to the specified debt"
                )

            if instalment["currency"] != transaction.currency:
                raise ValueError(
                    "Transaction currency must match the debt instalment currency"
                )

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
            reversal_of_id=row["reversal_of_id"],
            corrects_transaction_id=row["corrects_transaction_id"],
            income_source_id=row["income_source_id"],
            income_occurrence_id=row["income_occurrence_id"],
            expense_occurrence_id=row["expense_occurrence_id"],
            debt_id=row["debt_id"],
            debt_instalment_id=row["debt_instalment_id"],
        )
