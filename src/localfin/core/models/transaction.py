from dataclasses import dataclass
from datetime import UTC, date, datetime
from enum import StrEnum
from uuid import uuid4

from localfin.core.money import Money


class TransactionType(StrEnum):
    INCOME = "income"
    EXPENSE = "expense"
    TRANSFER = "transfer"


@dataclass(frozen=True, slots=True)
class Transaction:
    account_id: str
    transaction_type: TransactionType
    amount: int
    currency: str
    transaction_date: date
    category_id: str | None = None
    destination_account_id: str | None = None
    description: str = ""
    id: str = ""
    created_at: datetime | None = None
    reversal_of_id: str | None = None
    corrects_transaction_id: str | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.account_id, str) or not self.account_id.strip():
            raise ValueError("account_id cannot be empty")

        if not isinstance(self.transaction_type, TransactionType):
            raise TypeError("transaction_type must be a TransactionType")

        if isinstance(self.amount, bool) or not isinstance(self.amount, int):
            raise TypeError("amount must be an integer in minor units")

        if self.amount <= 0:
            raise ValueError("amount must be greater than zero")

        if self.currency not in Money.CURRENCY_EXPONENTS:
            raise ValueError(f"Unsupported currency: {self.currency}")

        if not isinstance(self.transaction_date, date) or isinstance(
            self.transaction_date, datetime
        ):
            raise TypeError("transaction_date must be a date, not a datetime")

        if self.category_id is not None and (
            not isinstance(self.category_id, str) or not self.category_id.strip()
        ):
            raise ValueError("category_id must be a non-empty string or None")

        if self.destination_account_id is not None and (
            not isinstance(self.destination_account_id, str)
            or not self.destination_account_id.strip()
        ):
            raise ValueError(
                "destination_account_id must be a non-empty string or None"
            )

        if self.transaction_type == TransactionType.TRANSFER:
            if self.destination_account_id is None:
                raise ValueError("A transfer requires a destination account")

            if self.destination_account_id == self.account_id:
                raise ValueError("Source and destination accounts must differ")

            if self.category_id is not None:
                raise ValueError("A transfer cannot have an income/expense category")

        elif self.destination_account_id is not None:
            raise ValueError("Only transfers can have a destination account")

        if not isinstance(self.description, str):
            raise TypeError("description must be a string")

        if not self.id:
            object.__setattr__(self, "id", str(uuid4()))
        elif not isinstance(self.id, str):
            raise TypeError("id must be a string")

        if self.created_at is None:
            object.__setattr__(
                self,
                "created_at",
                datetime.now(UTC),
            )
        elif (
            not isinstance(self.created_at, datetime)
            or self.created_at.tzinfo is None
            or self.created_at.utcoffset() is None
        ):
            raise ValueError("created_at must be a timezone-aware datetime")

        if self.reversal_of_id is not None:
            if (
                not isinstance(self.reversal_of_id, str)
                or not self.reversal_of_id.strip()
            ):
                raise ValueError("reversal_of_id must be a non-empty string or None")
            if self.reversal_of_id == self.id:
                raise ValueError("A transaction cannot reverse itself")

        if self.corrects_transaction_id is not None:
            if (
                not isinstance(self.corrects_transaction_id, str)
                or not self.corrects_transaction_id.strip()
            ):
                raise ValueError(
                    "corrects_transaction_id must be a non-empty string or None"
                )
            if self.corrects_transaction_id == self.id:
                raise ValueError("A transaction cannot correct itself")

        if self.reversal_of_id is not None and self.corrects_transaction_id is not None:
            raise ValueError("A transaction cannot be both a reversal and a correction")
