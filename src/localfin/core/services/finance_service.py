import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import replace
from datetime import date, datetime
from uuid import uuid4

from localfin.core.models.transaction import Transaction, TransactionType
from localfin.core.money import Money
from localfin.db.repositories.accounts import AccountRepository
from localfin.db.repositories.errors import RecordNotFoundError
from localfin.db.repositories.transactions import TransactionRepository


class FinanceService:
    """High-level financial operations."""

    def __init__(self, connection: sqlite3.Connection) -> None:
        self._connection = connection
        self._accounts = AccountRepository(connection)
        self._transactions = TransactionRepository(connection)

    @contextmanager
    def _atomic_operation(self) -> Iterator[None]:
        """Run a group of writes atomically without committing the caller's work."""
        started_transaction = not self._connection.in_transaction
        if started_transaction:
            self._connection.execute("BEGIN IMMEDIATE")

        savepoint = f"localfin_{uuid4().hex}"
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

    @staticmethod
    def _build_reversal(
        original: Transaction,
        *,
        reversal_date: date,
        reason: str,
    ) -> Transaction:
        return Transaction(
            account_id=original.account_id,
            destination_account_id=original.destination_account_id,
            category_id=original.category_id,
            transaction_type=original.transaction_type,
            amount=original.amount,
            currency=original.currency,
            transaction_date=reversal_date,
            description=f"Reversal of {original.id}: {reason.strip()}",
            reversal_of_id=original.id,
            income_source_id=original.income_source_id,
            income_occurrence_id=original.income_occurrence_id,
            expense_occurrence_id=original.expense_occurrence_id,
            debt_id=original.debt_id,
            debt_instalment_id=original.debt_instalment_id,
        )

    def record_transaction(
        self,
        transaction: Transaction,
    ) -> Transaction:
        """Record an income, expense or transfer transaction."""
        with self._atomic_operation():
            return self._transactions.create(transaction)

    def reverse_transaction(
        self,
        transaction_id: str,
        *,
        reason: str,
        reversal_date: date,
    ) -> Transaction:
        """Reverse a posted transaction without modifying its original record."""
        if not isinstance(transaction_id, str) or not transaction_id.strip():
            raise ValueError("transaction_id cannot be empty")

        if not isinstance(reason, str) or not reason.strip():
            raise ValueError("A non-empty reversal reason is required")

        if not isinstance(reversal_date, date) or isinstance(reversal_date, datetime):
            raise TypeError("reversal_date must be a date")

        with self._atomic_operation():
            original = self._transactions.get_by_id(transaction_id)

            if original is None:
                raise RecordNotFoundError(f"Transaction not found: {transaction_id}")

            if original.reversal_of_id is not None:
                raise ValueError("A reversal transaction cannot be reversed")

            if self._transactions.get_reversal_for(original.id) is not None:
                raise ValueError("Transaction has already been reversed")

            if self._transactions.get_correction_for(original.id) is not None:
                raise ValueError("Transaction has already been corrected")

            reversal = self._build_reversal(
                original,
                reversal_date=reversal_date,
                reason=reason,
            )
            return self._transactions.create(reversal, audit_reason=reason)

    def correct_transaction(
        self,
        transaction_id: str,
        replacement: Transaction,
        *,
        reason: str,
        correction_date: date,
    ) -> tuple[Transaction, Transaction]:
        """Correct a transaction while preserving its original history.

        Returns:
            (reversal_transaction, replacement_transaction)
        """
        if not isinstance(transaction_id, str) or not transaction_id.strip():
            raise ValueError("transaction_id cannot be empty")

        if not isinstance(replacement, Transaction):
            raise TypeError("replacement must be a Transaction")

        if not isinstance(reason, str) or not reason.strip():
            raise ValueError("A non-empty correction reason is required")

        if not isinstance(correction_date, date) or isinstance(
            correction_date, datetime
        ):
            raise TypeError("correction_date must be a date")

        if (
            replacement.reversal_of_id is not None
            or replacement.corrects_transaction_id is not None
        ):
            raise ValueError(
                "The replacement must be a new transaction without lineage"
            )

        with self._atomic_operation():
            original = self._transactions.get_by_id(transaction_id)

            if original is None:
                raise RecordNotFoundError(f"Transaction not found: {transaction_id}")

            if original.reversal_of_id is not None:
                raise ValueError("A reversal transaction cannot be corrected")

            if self._transactions.get_reversal_for(original.id) is not None:
                raise ValueError("Transaction has already been reversed")

            if self._transactions.get_correction_for(original.id) is not None:
                raise ValueError("Transaction has already been corrected")

            replacement_to_save = replacement

            if (
                original.transaction_type == TransactionType.INCOME
                and replacement.transaction_type == TransactionType.INCOME
                and replacement.income_source_id is None
                and replacement.income_occurrence_id is None
            ):
                replacement_to_save = replace(
                    replacement,
                    income_source_id=original.income_source_id,
                    income_occurrence_id=original.income_occurrence_id,
                )
            elif (
                original.transaction_type == TransactionType.EXPENSE
                and replacement.transaction_type == TransactionType.EXPENSE
            ):
                if (
                    original.expense_occurrence_id is not None
                    and replacement.expense_occurrence_id is None
                    and replacement.debt_id is None
                ):
                    replacement_to_save = replace(
                        replacement,
                        expense_occurrence_id=original.expense_occurrence_id,
                    )
                elif (
                    original.debt_id is not None
                    and replacement.expense_occurrence_id is None
                ):
                    if replacement.debt_id is None and (
                        replacement.debt_instalment_id is None
                    ):
                        replacement_to_save = replace(
                            replacement,
                            debt_id=original.debt_id,
                            debt_instalment_id=original.debt_instalment_id,
                        )
                    elif (
                        replacement.debt_id == original.debt_id
                        and original.debt_instalment_id is not None
                        and replacement.debt_instalment_id is None
                    ):
                        replacement_to_save = replace(
                            replacement,
                            debt_instalment_id=original.debt_instalment_id,
                        )
            elif (
                original.transaction_type == TransactionType.DEBT_PRINCIPAL_REPAYMENT
                and replacement.transaction_type
                == TransactionType.DEBT_PRINCIPAL_REPAYMENT
                and replacement.debt_id == original.debt_id
                and original.debt_instalment_id is not None
                and replacement.debt_instalment_id is None
            ):
                replacement_to_save = replace(
                    replacement,
                    debt_instalment_id=original.debt_instalment_id,
                )

            corrected = replace(
                replacement_to_save,
                corrects_transaction_id=original.id,
            )
            persisted_replacement = self._transactions.create(
                corrected,
                audit_reason=reason,
            )

            reversal = self._build_reversal(
                original,
                reversal_date=correction_date,
                reason=reason,
            )
            persisted_reversal = self._transactions.create(
                reversal,
                audit_reason=reason,
            )

            return (persisted_reversal, persisted_replacement)

    def transfer_funds(
        self,
        *,
        source_account_id: str,
        destination_account_id: str,
        amount: Money,
        transaction_date: date,
        description: str = "",
    ) -> Transaction:
        """Transfer money between two accounts of the same currency.

        This method inserts one transfer record. The caller owns the
        database transaction and controls commit or rollback.
        """

        if not isinstance(amount, Money):
            raise TypeError("amount must be a Money instance")

        if amount.minor_units <= 0:
            raise ValueError("Transfer amount must be greater than zero")

        if not isinstance(source_account_id, str) or not source_account_id.strip():
            raise ValueError("source_account_id cannot be empty")

        if (
            not isinstance(destination_account_id, str)
            or not destination_account_id.strip()
        ):
            raise ValueError("destination_account_id cannot be empty")

        if source_account_id == destination_account_id:
            raise ValueError("Source and destination accounts must be different")

        if not isinstance(transaction_date, date) or isinstance(
            transaction_date, datetime
        ):
            raise TypeError("transaction_date must be a date")

        source = self._accounts.get_by_id(source_account_id)

        if source is None:
            raise RecordNotFoundError(f"Source account not found: {source_account_id}")

        destination = self._accounts.get_by_id(destination_account_id)

        if destination is None:
            raise RecordNotFoundError(
                f"Destination account not found: {destination_account_id}"
            )

        if not source.is_active or not destination.is_active:
            raise ValueError("Transfers require active accounts")

        if source.currency != destination.currency:
            raise ValueError("Cross-currency transfers are not supported yet")

        if amount.currency != source.currency:
            raise ValueError("Transfer currency must match both account currencies")

        transaction = Transaction(
            account_id=source.id,
            destination_account_id=destination.id,
            transaction_type=TransactionType.TRANSFER,
            amount=amount.minor_units,
            currency=amount.currency,
            transaction_date=transaction_date,
            description=description,
        )

        with self._atomic_operation():
            return self._transactions.create(transaction)
