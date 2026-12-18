from decimal import Decimal

import pytest

from localfin.core.money import Money


def test_inr_conversion():
    money = Money.from_major("1250.50", "INR")

    assert money.minor_units == 125050
    assert money.major_units == Decimal("1250.50")


def test_jpy_conversion():
    money = Money.from_major("1250", "JPY")

    assert money.minor_units == 1250
    assert money.exponent == 0


def test_kwd_conversion():
    money = Money.from_major("1.250", "KWD")

    assert money.minor_units == 1250
    assert money.exponent == 3


def test_money_addition():
    first = Money.from_major("100.50", "INR")
    second = Money.from_major("50.25", "INR")

    result = first + second

    assert result.minor_units == 15075


def test_money_subtraction():
    first = Money.from_major("100", "INR")
    second = Money.from_major("30", "INR")

    result = first - second

    assert result.minor_units == 7000


def test_currency_mismatch():
    inr = Money.from_major("100", "INR")
    jpy = Money.from_major("100", "JPY")

    with pytest.raises(ValueError):
        _ = inr + jpy


def test_float_rejected():
    with pytest.raises(TypeError):
        Money.from_major(100.50, "INR")


def test_excess_decimal_places_rejected():
    with pytest.raises(ValueError):
        Money.from_major("100.555", "INR")


def test_negative_amount():
    money = Money.from_major("-100", "INR")

    assert money.minor_units == -10000


def test_invalid_currency():
    with pytest.raises(ValueError):
        Money.from_major("100", "XYZ")
