import sqlite3
from dataclasses import dataclass
from datetime import date, datetime

from localfin.core.account import Account
from localfin.core.money import Money
from localfin.db.repositories.accounts import AccountRepository
from localfin.db.repositories.errors import RecordNotFoundError


@dataclass(frozen=True, slots=True)
class AccountBalance:
    """Computed monetary balance for a single account."""

    account_id: str
    account_name: str
    balance: Money
    as_of: date | None = None


class BalanceService:
    """Calculate current and historical account balances."""

    def __init__(self, connection: sqlite3.Connection) -> None:
        self._connection = connection
        self._accounts = AccountRepository(connection)

    def get_balance(
        self,
        account_id: str,
        *,
        as_of: date | None = None,
    ) -> AccountBalance:
        """Return the balance for one account, optionally as of a past date."""
        if not isinstance(account_id, str) or not account_id.strip():
            raise ValueError("account_id cannot be empty")

        self._validate_as_of(as_of)

        account = self._accounts.get_by_id(account_id)
        if account is None:
            raise RecordNotFoundError(f"Account not found: {account_id}")

        return self._build_account_balance(account, as_of)

    def list_balances(
        self,
        *,
        include_inactive: bool = True,
        as_of: date | None = None,
    ) -> list[AccountBalance]:
        """Return balances for all matching accounts."""
        self._validate_as_of(as_of)

        accounts = self._accounts.list_all(include_inactive=include_inactive)
        return [self._build_account_balance(account, as_of) for account in accounts]

    def _build_account_balance(
        self,
        account: Account,
        as_of: date | None,
    ) -> AccountBalance:
        query = """
            SELECT COALESCE(
                SUM(
                    CASE
                        WHEN transaction_type = 'income' AND account_id = ? THEN amount
                        WHEN transaction_type = 'expense' AND account_id = ? THEN -amount
                        WHEN transaction_type = 'transfer' AND account_id = ? THEN -amount
                        WHEN transaction_type = 'transfer' AND destination_account_id = ? THEN amount
                        ELSE 0
                    END
                ),
                0
            ) AS net_change
            FROM transactions
            WHERE (account_id = ? OR destination_account_id = ?)
        """
        parameters: list[str] = [account.id] * 6

        if as_of is not None:
            query += " AND transaction_date <= ?"
            parameters.append(as_of.isoformat())

        net_change = self._connection.execute(query, parameters).fetchone()[
            "net_change"
        ]

        return AccountBalance(
            account_id=account.id,
            account_name=account.name,
            balance=Money(
                minor_units=account.opening_balance + net_change,
                currency=account.currency,
            ),
            as_of=as_of,
        )

    @staticmethod
    def _validate_as_of(as_of: date | None) -> None:
        if as_of is not None and (
            not isinstance(as_of, date) or isinstance(as_of, datetime)
        ):
            raise TypeError("as_of must be a date or None")
