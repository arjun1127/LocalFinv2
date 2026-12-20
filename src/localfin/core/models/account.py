from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from uuid import uuid4


class AccountType(StrEnum):
    CASH = "cash"
    BANK = "bank"
    WALLET = "wallet"
    INVESTMENT = "investment"


@dataclass(frozen=True, slots=True)
class Account:
    name: str
    account_type: AccountType
    currency: str = "INR"
    opening_balance: float = 0
    is_active: bool = True
    id: str = ""
    created_at: datetime | None = None

    def __post_init__(self) -> None:
        if not self.name.strip():
            raise ValueError("Account name cannot be empty")

        if not isinstance(self.account_type, AccountType):
            raise TypeError("account_type must be an AccountType")

        if self.currency not in (
            "INR",
            "USD",
            "EUR",
            "GBP",
            "JPY",
            "KRW",
            "KWD",
            "BHD",
            "OMR",
            "JOD",
            "TND",
            "VND",
            "CLP",
        ):
            raise ValueError(f"Unsupported currency: {self.currency}")

        if isinstance(self.opening_balance, bool) or not isinstance(
            self.opening_balance, int
        ):
            raise TypeError("opening_balance must be an integer")

        if not self.id:
            object.__setattr__(self, "id", str(uuid4()))

        if self.created_at is None:
            object.__setattr__(self, "created_at", datetime.now().astimezone())
