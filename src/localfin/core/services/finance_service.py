import sqlite3
from datetime import date, datetime

from localfin.core.models.transaction import Transaction, TransactionType
from localfin.core.money import Money
from localfin.db.repositories.accounts import AccountRepository
from localfin.db.repositories.errors import RecordNotFoundError
from localfin.db.repositories.transactions import TransactionRepository


class FinanceService:
    """High-level financial operations."""

    def __init__(self, connection: sqlite3.Connection) -> None:
        self._accounts = AccountRepository(connection)
        self._transactions = TransactionRepository(connection)

    def record_transaction(
        self,
        transaction: Transaction,
    ) -> Transaction:
        """Record an income, expense or transfer transaction."""
        return self._transactions.create(transaction)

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

        return self._transactions.create(transaction)
