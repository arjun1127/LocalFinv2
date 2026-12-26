import sqlite3
from dataclasses import dataclass
from datetime import date, datetime

from localfin.core.models.account import Account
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
                    (
                        CASE
                            WHEN t.account_id = ?
                                AND t.transaction_type IN ('income', 'loan_proceeds')
                            THEN t.amount

                            WHEN t.account_id = ?
                                AND t.transaction_type IN (
                                    'expense',
                                    'transfer',
                                    'debt_principal_repayment'
                                )
                            THEN -t.amount

                            WHEN t.destination_account_id = ?
                                AND t.transaction_type = 'transfer'
                            THEN t.amount

                            ELSE 0
                        END
                    )
                    *
                    CASE
                        WHEN t.reversal_of_id IS NOT NULL THEN -1
                        ELSE 1
                    END
                ),
                0
            ) AS net_movement
            FROM transactions t
            WHERE (t.account_id = ? OR t.destination_account_id = ?)
        """
        parameters: list[str] = [account.id] * 5

        if as_of is not None:
            query += " AND t.transaction_date <= ?"
            parameters.append(as_of.isoformat())

        net_movement = self._connection.execute(query, parameters).fetchone()[
            "net_movement"
        ]

        return AccountBalance(
            account_id=account.id,
            account_name=account.name,
            balance=Money(
                minor_units=account.opening_balance + net_movement,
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
