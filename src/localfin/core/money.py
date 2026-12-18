from dataclasses import dataclass
from decimal import Decimal
from typing import ClassVar


@dataclass(frozen=True, slots=True)
class Money:
    """
    Represents an exact monetary amount.

    Amounts are stored as integer minor units.
    Example: INR 1250.50 = 125050 paise.
    """

    minor_units: int
    currency: str

    CURRENCY_EXPONENTS: ClassVar[dict[str, int]] = {
        "INR": 2,
        "USD": 2,
        "EUR": 2,
        "GBP": 2,
        "JPY": 0,
        "KRW": 0,
        "KWD": 3,
        "BHD": 3,
        "OMR": 3,
        "JOD": 3,
        "TND": 3,
        "VND": 0,
        "CLP": 0,
    }

    def __post_init__(self):
        if isinstance(self.minor_units, bool) or not isinstance(self.minor_units, int):
            raise TypeError("minor_units must be an integer")

        if self.currency not in self.CURRENCY_EXPONENTS:
            raise ValueError(f"Unsupported currency: {self.currency}")

    @property
    def exponent(self) -> int:
        return self.CURRENCY_EXPONENTS[self.currency]

    @classmethod
    def from_major(
        cls,
        amount: str | float | Decimal,
        currency: str,
    ) -> "Money":
        """Convert a major-unit amount into minor units."""

        if isinstance(amount, (bool, float)):
            raise TypeError("Use str, int or Decimal instead of float")

        value = Decimal(amount)

        if not value.is_finite():
            raise ValueError("Amount must be finite")

        exponent = cls.CURRENCY_EXPONENTS.get(currency)

        if exponent is None:
            raise ValueError(f"Unsupported currency: {currency}")

        scaled = value.scaleb(exponent)

        if scaled != scaled.to_integral_value():
            raise ValueError(f"{currency} supports {exponent} decimal places")

        return cls(
            minor_units=int(scaled),
            currency=currency,
        )

    @property
    def major_units(self) -> Decimal:
        """Return the monetary amount in major units."""
        return Decimal(self.minor_units).scaleb(-self.exponent)

    def _check_currency(self, other: "Money") -> None:
        if not isinstance(other, Money):
            raise TypeError("Operation requires another Money object")

        if self.currency != other.currency:
            raise ValueError(f"Currency mismatch: {self.currency} != {other.currency}")

    def __add__(self, other: "Money") -> "Money":
        self._check_currency(other)

        return Money(
            self.minor_units + other.minor_units,
            self.currency,
        )

    def __sub__(self, other: "Money") -> "Money":
        self._check_currency(other)

        return Money(
            self.minor_units - other.minor_units,
            self.currency,
        )

    def __neg__(self) -> "Money":
        return Money(-self.minor_units, self.currency)

    def __str__(self) -> str:
        return f"{self.currency} {self.major_units:,.{self.exponent}f}"
