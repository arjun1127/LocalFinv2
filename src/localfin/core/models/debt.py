"""Domain models for debts, interest-rate history and repayment schedules."""

from dataclasses import dataclass
from datetime import UTC, date, datetime
from enum import StrEnum
from uuid import uuid4

from localfin.core.money import Money

MAX_INTEREST_RATE_BPS = 100_000  # 1000.00% APR safety ceiling


class DebtType(StrEnum):
    PERSONAL_LOAN = "personal_loan"
    CREDIT_CARD = "credit_card"
    INFORMAL = "informal"
    EDUCATION_LOAN = "education_loan"
    AUTO_LOAN = "auto_loan"
    MORTGAGE = "mortgage"
    OTHER = "other"


class InterestType(StrEnum):
    NONE = "none"
    FIXED = "fixed"
    VARIABLE = "variable"


class DebtStatus(StrEnum):
    ACTIVE = "active"
    CLOSED = "closed"


class DebtInstalmentState(StrEnum):
    OPEN = "open"
    WAIVED = "waived"
    CANCELLED = "cancelled"


class DebtInstalmentStatus(StrEnum):
    UPCOMING = "upcoming"
    DUE = "due"
    OVERDUE = "overdue"
    PARTIALLY_PAID = "partially_paid"
    PAID = "paid"
    WAIVED = "waived"
    CANCELLED = "cancelled"


def _validate_identifier(value: str, field_name: str) -> None:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field_name} must be a non-empty string")


def _validate_date(value: date, field_name: str) -> None:
    if not isinstance(value, date) or isinstance(value, datetime):
        raise TypeError(f"{field_name} must be a date")


def _validate_currency(value: str) -> None:
    if not isinstance(value, str):
        raise TypeError("currency must be a string")

    if value not in Money.CURRENCY_EXPONENTS:
        raise ValueError(f"Unsupported currency: {value}")


def _validate_int(value: int, field_name: str) -> None:
    if isinstance(value, bool) or not isinstance(value, int):
        raise TypeError(f"{field_name} must be an integer")


def _validate_rate_bps(value: int) -> None:
    _validate_int(value, "annual_interest_rate_bps")

    if value < 0 or value > MAX_INTEREST_RATE_BPS:
        raise ValueError(
            f"annual_interest_rate_bps must be between 0 and {MAX_INTEREST_RATE_BPS}"
        )


def _initialize_timestamp(instance: object, value: datetime | None) -> None:
    if value is None:
        object.__setattr__(instance, "created_at", datetime.now(UTC))
        return

    if (
        not isinstance(value, datetime)
        or value.tzinfo is None
        or value.utcoffset() is None
    ):
        raise ValueError("created_at must be a timezone-aware datetime")


@dataclass(frozen=True, slots=True)
class Debt:
    """A liability owed to a lender.

    Monetary amounts are stored in integer minor units.
    Interest rates use integer basis points (e.g. 850 = 8.50% APR).
    """

    name: str
    lender: str
    debt_type: DebtType
    original_principal: int
    currency: str
    interest_type: InterestType
    start_date: date

    annual_interest_rate_bps: int = 0
    opening_balance: int = 0
    maturity_date: date | None = None
    default_account_id: str | None = None
    interest_category_id: str | None = None
    status: DebtStatus = DebtStatus.ACTIVE
    notes: str = ""
    id: str = ""
    created_at: datetime | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.name, str) or not self.name.strip():
            raise ValueError("Debt name cannot be empty")

        if not isinstance(self.lender, str) or not self.lender.strip():
            raise ValueError("Lender cannot be empty")

        if not isinstance(self.debt_type, DebtType):
            raise TypeError("debt_type must be a DebtType")

        _validate_int(self.original_principal, "original_principal")
        if self.original_principal <= 0:
            raise ValueError("original_principal must be greater than zero")

        _validate_currency(self.currency)

        if not isinstance(self.interest_type, InterestType):
            raise TypeError("interest_type must be an InterestType")

        _validate_rate_bps(self.annual_interest_rate_bps)
        if (
            self.interest_type == InterestType.NONE
            and self.annual_interest_rate_bps != 0
        ):
            raise ValueError("Interest-free debts must have annual_interest_rate_bps=0")

        _validate_int(self.opening_balance, "opening_balance")
        if self.opening_balance < 0:
            raise ValueError("opening_balance cannot be negative")
        if self.opening_balance > self.original_principal:
            raise ValueError("opening_balance cannot exceed original_principal")

        _validate_date(self.start_date, "start_date")

        if self.maturity_date is not None:
            _validate_date(self.maturity_date, "maturity_date")
            if self.maturity_date < self.start_date:
                raise ValueError("maturity_date cannot be before start_date")

        if self.default_account_id is not None:
            _validate_identifier(self.default_account_id, "default_account_id")

        if self.interest_category_id is not None:
            _validate_identifier(self.interest_category_id, "interest_category_id")

        if not isinstance(self.status, DebtStatus):
            raise TypeError("status must be a DebtStatus")

        if not isinstance(self.notes, str):
            raise TypeError("notes must be a string")

        if not isinstance(self.id, str):
            raise TypeError("id must be a string")

        if not self.id:
            object.__setattr__(self, "id", str(uuid4()))
        else:
            _validate_identifier(self.id, "id")

        _initialize_timestamp(self, self.created_at)


@dataclass(frozen=True, slots=True)
class DebtRateChange:
    """Append-only record of an interest-rate effective date for a debt."""

    debt_id: str
    effective_date: date
    annual_interest_rate_bps: int
    notes: str = ""
    id: str = ""
    created_at: datetime | None = None

    def __post_init__(self) -> None:
        _validate_identifier(self.debt_id, "debt_id")
        _validate_date(self.effective_date, "effective_date")
        _validate_rate_bps(self.annual_interest_rate_bps)

        if not isinstance(self.notes, str):
            raise TypeError("notes must be a string")

        if not isinstance(self.id, str):
            raise TypeError("id must be a string")

        if not self.id:
            object.__setattr__(self, "id", str(uuid4()))
        else:
            _validate_identifier(self.id, "id")

        _initialize_timestamp(self, self.created_at)


@dataclass(frozen=True, slots=True)
class DebtInstalment:
    """A scheduled repayment obligation split into principal and interest."""

    debt_id: str
    due_date: date
    currency: str
    principal_due: int = 0
    interest_due: int = 0
    state: DebtInstalmentState = DebtInstalmentState.OPEN
    id: str = ""
    created_at: datetime | None = None

    def __post_init__(self) -> None:
        _validate_identifier(self.debt_id, "debt_id")
        _validate_date(self.due_date, "due_date")
        _validate_currency(self.currency)

        _validate_int(self.principal_due, "principal_due")
        _validate_int(self.interest_due, "interest_due")

        if self.principal_due < 0:
            raise ValueError("principal_due cannot be negative")
        if self.interest_due < 0:
            raise ValueError("interest_due cannot be negative")
        if self.principal_due + self.interest_due <= 0:
            raise ValueError(
                "At least one of principal_due or interest_due must be greater than zero"
            )

        if not isinstance(self.state, DebtInstalmentState):
            raise TypeError("state must be a DebtInstalmentState")

        if not isinstance(self.id, str):
            raise TypeError("id must be a string")

        if not self.id:
            object.__setattr__(self, "id", str(uuid4()))
        else:
            _validate_identifier(self.id, "id")

        _initialize_timestamp(self, self.created_at)

    @property
    def total_due(self) -> int:
        return self.principal_due + self.interest_due

    def payment_status(
        self,
        principal_paid: int,
        interest_paid: int,
        *,
        as_of: date,
    ) -> DebtInstalmentStatus:
        """Calculate instalment status from effective principal & interest payments."""
        _validate_date(as_of, "as_of")
        _validate_int(principal_paid, "principal_paid")
        _validate_int(interest_paid, "interest_paid")

        if principal_paid < 0:
            raise ValueError("principal_paid cannot be negative")
        if interest_paid < 0:
            raise ValueError("interest_paid cannot be negative")

        if self.state == DebtInstalmentState.WAIVED:
            return DebtInstalmentStatus.WAIVED

        if self.state == DebtInstalmentState.CANCELLED:
            return DebtInstalmentStatus.CANCELLED

        if principal_paid >= self.principal_due and interest_paid >= self.interest_due:
            return DebtInstalmentStatus.PAID

        if principal_paid > 0 or interest_paid > 0:
            return DebtInstalmentStatus.PARTIALLY_PAID

        if as_of < self.due_date:
            return DebtInstalmentStatus.UPCOMING

        if as_of == self.due_date:
            return DebtInstalmentStatus.DUE

        return DebtInstalmentStatus.OVERDUE
