from dataclasses import dataclass
from enum import StrEnum
from uuid import uuid4


class CategoryType(StrEnum):
    INCOME = "income"
    EXPENSE = "expense"


@dataclass(frozen=True, slots=True)
class Category:
    name: str
    category_type: CategoryType
    is_system: bool = False
    id: str = ""

    def __post_init__(self) -> None:
        if not isinstance(self.name, str) or not self.name.strip():
            raise ValueError("Category name cannot be empty")

        if not isinstance(self.category_type, CategoryType):
            raise TypeError("category_type must be a CategoryType")

        if not isinstance(self.is_system, bool):
            raise TypeError("is_system must be a boolean")

        if not self.id:
            object.__setattr__(self, "id", str(uuid4()))
        elif not isinstance(self.id, str):
            raise TypeError("id must be a string")
