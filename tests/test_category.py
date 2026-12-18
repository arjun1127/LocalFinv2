from typing import Any

import pytest

from localfin.core.models.category import Category, CategoryType


def test_create_income_category():
    category = Category("Salary", CategoryType.INCOME)

    assert category.name == "Salary"
    assert category.category_type == CategoryType.INCOME
    assert category.is_system is False


def test_create_expense_category():
    category = Category("Food", CategoryType.EXPENSE)

    assert category.category_type == CategoryType.EXPENSE


def test_category_gets_unique_id():
    first = Category("Food", CategoryType.EXPENSE)
    second = Category("Travel", CategoryType.EXPENSE)

    assert first.id != second.id


def test_empty_category_name_rejected():
    with pytest.raises(ValueError):
        Category("   ", CategoryType.EXPENSE)


def test_invalid_category_type_rejected():
    invalid_type: Any = "expense"

    with pytest.raises(TypeError):
        Category("Food", invalid_type)


def test_invalid_is_system_rejected():
    invalid_is_system: Any = 1

    with pytest.raises(TypeError):
        Category("Food", CategoryType.EXPENSE, is_system=invalid_is_system)


def test_category_is_immutable():
    category = Category("Food", CategoryType.EXPENSE)
    target: Any = category

    with pytest.raises(AttributeError):
        target.name = "Travel"
