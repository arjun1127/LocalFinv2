from dataclasses import dataclass
from datetime import UTC, date, datetime
from enum import StrEnum
from uuid import uuid4

from localfin.core.money import Money


class TransactionType(StrEnum):
    INCOME = "income"
    EXPENSE = "expense"
    TRANSFER = "transfer"
    LOAN_PROCEEDS = "loan_proceeds"
    DEBT_PRINCIPAL_REPAYMENT = "debt_principal_repayment"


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
    income_source_id: str | None = None
    income_occurrence_id: str | None = None
    expense_occurrence_id: str | None = None
    debt_id: str | None = None
    debt_instalment_id: str | None = None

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

        for field_name, value in (
            ("income_source_id", self.income_source_id),
            ("income_occurrence_id", self.income_occurrence_id),
            ("expense_occurrence_id", self.expense_occurrence_id),
            ("debt_id", self.debt_id),
            ("debt_instalment_id", self.debt_instalment_id),
        ):
            if value is not None and (not isinstance(value, str) or not value.strip()):
                raise ValueError(f"{field_name} must be a non-empty string or None")

        if self.income_occurrence_id is not None and self.income_source_id is None:
            raise ValueError("An income occurrence requires an income source")

        if self.transaction_type != TransactionType.INCOME and (
            self.income_source_id is not None or self.income_occurrence_id is not None
        ):
            raise ValueError("Only income transactions can reference income records")

        if (
            self.transaction_type != TransactionType.EXPENSE
            and self.expense_occurrence_id is not None
        ):
            raise ValueError(
                "Only expense transactions can reference expense occurrences"
            )

        if self.transaction_type in (
            TransactionType.LOAN_PROCEEDS,
            TransactionType.DEBT_PRINCIPAL_REPAYMENT,
        ):
            if self.category_id is not None:
                raise ValueError(
                    "Loan proceeds and principal repayments cannot have a category"
                )
            if self.debt_id is None:
                raise ValueError(
                    f"{self.transaction_type.value} transactions require a debt_id"
                )

        if (
            self.transaction_type == TransactionType.LOAN_PROCEEDS
            and self.debt_instalment_id is not None
        ):
            raise ValueError("Loan proceeds cannot reference a debt instalment")

        if self.debt_instalment_id is not None and self.debt_id is None:
            raise ValueError("A debt instalment requires a debt_id")

        if self.transaction_type in (
            TransactionType.INCOME,
            TransactionType.TRANSFER,
        ) and (self.debt_id is not None or self.debt_instalment_id is not None):
            raise ValueError(
                "Income and transfer transactions cannot reference debt records"
            )

        if self.expense_occurrence_id is not None and self.debt_id is not None:
            raise ValueError(
                "An expense cannot reference both an expense occurrence and a debt"
            )
