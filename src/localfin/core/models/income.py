"""Domain models for income sources, schedules and expected payments."""

from dataclasses import dataclass
from datetime import UTC, date, datetime
from enum import StrEnum
from uuid import uuid4

from localfin.core.money import Money


class IncomeSourceType(StrEnum):
    EMPLOYMENT = "employment"
    FREELANCE = "freelance"
    BUSINESS = "business"
    RENTAL = "rental"
    INVESTMENT = "investment"
    PENSION = "pension"
    GOVERNMENT = "government"
    OTHER = "other"


class IncomeFrequency(StrEnum):
    ONCE = "once"
    WEEKLY = "weekly"
    MONTHLY = "monthly"
    YEARLY = "yearly"


class IncomeOccurrenceState(StrEnum):
    OPEN = "open"
    SKIPPED = "skipped"
    CANCELLED = "cancelled"


class IncomePaymentStatus(StrEnum):
    UPCOMING = "upcoming"
    DUE = "due"
    OVERDUE = "overdue"
    PARTIALLY_RECEIVED = "partially_received"
    RECEIVED = "received"
    SKIPPED = "skipped"
    CANCELLED = "cancelled"


def _validate_identifier(value: str, field_name: str) -> None:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field_name} must be a non-empty string")


def _initialize_timestamp(instance: object, value: datetime | None) -> None:
    if value is None:
        object.__setattr__(
            instance,
            "created_at",
            datetime.now(UTC),
        )
        return

    if (
        not isinstance(value, datetime)
        or value.tzinfo is None
        or value.utcoffset() is None
    ):
        raise ValueError("created_at must be a timezone-aware datetime")


def _validate_date(value: date, field_name: str) -> None:
    if not isinstance(value, date) or isinstance(value, datetime):
        raise TypeError(f"{field_name} must be a date")


def _validate_amount(value: int, field_name: str) -> None:
    if isinstance(value, bool) or not isinstance(value, int):
        raise TypeError(f"{field_name} must be an integer in minor units")

    if value <= 0:
        raise ValueError(f"{field_name} must be greater than zero")


def _validate_currency(value: str) -> None:
    if not isinstance(value, str):
        raise TypeError("currency must be a string")

    if value not in Money.CURRENCY_EXPONENTS:
        raise ValueError(f"Unsupported currency: {value}")


@dataclass(frozen=True, slots=True)
class IncomeSource:
    name: str
    source_type: IncomeSourceType
    description: str = ""
    is_active: bool = True
    id: str = ""
    created_at: datetime | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.name, str) or not self.name.strip():
            raise ValueError("Income source name cannot be empty")

        if not isinstance(self.source_type, IncomeSourceType):
            raise TypeError("source_type must be an IncomeSourceType")

        if not isinstance(self.description, str):
            raise TypeError("description must be a string")

        if not isinstance(self.is_active, bool):
            raise TypeError("is_active must be a boolean")

        if not isinstance(self.id, str):
            raise TypeError("id must be a string")

        if not self.id:
            object.__setattr__(self, "id", str(uuid4()))
        else:
            _validate_identifier(self.id, "id")

        _initialize_timestamp(self, self.created_at)


@dataclass(frozen=True, slots=True)
class IncomeSchedule:
    income_source_id: str
    name: str
    frequency: IncomeFrequency
    expected_amount: int
    currency: str
    category_id: str
    receiving_account_id: str
    start_date: date

    interval_count: int = 1
    end_date: date | None = None
    is_active: bool = True
    id: str = ""
    created_at: datetime | None = None

    def __post_init__(self) -> None:
        _validate_identifier(self.income_source_id, "income_source_id")
        _validate_identifier(self.category_id, "category_id")
        _validate_identifier(self.receiving_account_id, "receiving_account_id")

        if not isinstance(self.name, str) or not self.name.strip():
            raise ValueError("Income schedule name cannot be empty")

        if not isinstance(self.frequency, IncomeFrequency):
            raise TypeError("frequency must be an IncomeFrequency")

        _validate_amount(self.expected_amount, "expected_amount")
        _validate_currency(self.currency)

        if isinstance(self.interval_count, bool) or not isinstance(
            self.interval_count, int
        ):
            raise TypeError("interval_count must be an integer")

        if self.interval_count <= 0:
            raise ValueError("interval_count must be greater than zero")

        if self.frequency == IncomeFrequency.ONCE and self.interval_count != 1:
            raise ValueError("One-time schedules must have interval_count=1")

        _validate_date(self.start_date, "start_date")

        if self.end_date is not None:
            _validate_date(self.end_date, "end_date")

            if self.end_date < self.start_date:
                raise ValueError("end_date cannot be before start_date")

        if not isinstance(self.is_active, bool):
            raise TypeError("is_active must be a boolean")

        if not isinstance(self.id, str):
            raise TypeError("id must be a string")

        if not self.id:
            object.__setattr__(self, "id", str(uuid4()))
        else:
            _validate_identifier(self.id, "id")

        _initialize_timestamp(self, self.created_at)


@dataclass(frozen=True, slots=True)
class IncomeOccurrence:
    schedule_id: str
    due_date: date
    expected_amount: int
    currency: str

    state: IncomeOccurrenceState = IncomeOccurrenceState.OPEN
    id: str = ""
    created_at: datetime | None = None

    def __post_init__(self) -> None:
        _validate_identifier(self.schedule_id, "schedule_id")
        _validate_date(self.due_date, "due_date")
        _validate_amount(self.expected_amount, "expected_amount")
        _validate_currency(self.currency)

        if not isinstance(self.state, IncomeOccurrenceState):
            raise TypeError("state must be an IncomeOccurrenceState")

        if not isinstance(self.id, str):
            raise TypeError("id must be a string")

        if not self.id:
            object.__setattr__(self, "id", str(uuid4()))
        else:
            _validate_identifier(self.id, "id")

        _initialize_timestamp(self, self.created_at)

    def payment_status(
        self,
        received_amount: int,
        *,
        as_of: date,
    ) -> IncomePaymentStatus:
        """Calculate payment status without storing derived state."""

        _validate_date(as_of, "as_of")

        if isinstance(received_amount, bool) or not isinstance(received_amount, int):
            raise TypeError("received_amount must be an integer")

        if received_amount < 0:
            raise ValueError("received_amount cannot be negative")

        if self.state == IncomeOccurrenceState.SKIPPED:
            return IncomePaymentStatus.SKIPPED

        if self.state == IncomeOccurrenceState.CANCELLED:
            return IncomePaymentStatus.CANCELLED

        if received_amount >= self.expected_amount:
            return IncomePaymentStatus.RECEIVED

        if received_amount > 0:
            return IncomePaymentStatus.PARTIALLY_RECEIVED

        if as_of < self.due_date:
            return IncomePaymentStatus.UPCOMING

        if as_of == self.due_date:
            return IncomePaymentStatus.DUE

        return IncomePaymentStatus.OVERDUE
