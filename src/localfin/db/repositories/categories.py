import sqlite3

from localfin.core.models.category import Category, CategoryType
from localfin.db.repositories.errors import RecordNotFoundError


class CategoryRepository:
    """Database operations for transaction categories."""

    def __init__(self, connection: sqlite3.Connection) -> None:
        self._connection = connection

    def create(self, category: Category) -> Category:
        if not isinstance(category, Category):
            raise TypeError("category must be a Category instance")

        self._connection.execute(
            """
            INSERT INTO categories (
                id,
                name,
                category_type,
                is_system
            )
            VALUES (?, ?, ?, ?)
            """,
            (
                category.id,
                category.name,
                category.category_type.value,
                int(category.is_system),
            ),
        )

        return category

    def get_by_id(self, category_id: str) -> Category | None:
        row = self._connection.execute(
            "SELECT * FROM categories WHERE id = ?",
            (category_id,),
        ).fetchone()

        return self._to_model(row) if row else None

    def list_all(
        self,
        *,
        category_type: CategoryType | None = None,
        include_system: bool = True,
    ) -> list[Category]:
        conditions: list[str] = []
        parameters: list[str] = []

        if category_type is not None:
            if not isinstance(category_type, CategoryType):
                raise TypeError("category_type must be a CategoryType or None")

            conditions.append("category_type = ?")
            parameters.append(category_type.value)

        if not include_system:
            conditions.append("is_system = 0")

        query = "SELECT * FROM categories"

        if conditions:
            query += " WHERE " + " AND ".join(conditions)

        query += " ORDER BY name COLLATE NOCASE, id"

        rows = self._connection.execute(
            query,
            parameters,
        ).fetchall()

        return [self._to_model(row) for row in rows]

    def update(self, category: Category) -> Category:
        if not isinstance(category, Category):
            raise TypeError("category must be a Category instance")

        existing = self._connection.execute(
            """
            SELECT category_type
            FROM categories
            WHERE id = ?
            """,
            (category.id,),
        ).fetchone()

        if existing is None:
            raise RecordNotFoundError(f"Category not found: {category.id}")

        if existing["category_type"] != category.category_type.value:
            has_transactions = self._connection.execute(
                """
                SELECT EXISTS (
                    SELECT 1
                    FROM transactions
                    WHERE category_id = ?
                )
                """,
                (category.id,),
            ).fetchone()[0]

            if has_transactions:
                raise ValueError(
                    "Cannot change category type after transactions "
                    "have been assigned to it."
                )

            has_schedules = self._connection.execute(
                """
                SELECT EXISTS (
                    SELECT 1
                    FROM income_schedules
                    WHERE category_id = ?
                )
                OR EXISTS (
                    SELECT 1
                    FROM expense_schedules
                    WHERE category_id = ?
                )
                OR EXISTS (
                    SELECT 1
                    FROM debts
                    WHERE interest_category_id = ?
                )
                """,
                (category.id, category.id, category.id),
            ).fetchone()[0]

            if has_schedules:
                raise ValueError(
                    "Cannot change category type while schedules or debts reference it."
                )

        self._connection.execute(
            """
            UPDATE categories
            SET
                name = ?,
                category_type = ?,
                is_system = ?
            WHERE id = ?
            """,
            (
                category.name,
                category.category_type.value,
                int(category.is_system),
                category.id,
            ),
        )

        return category

    @staticmethod
    def _to_model(row: sqlite3.Row) -> Category:
        return Category(
            id=row["id"],
            name=row["name"],
            category_type=CategoryType(row["category_type"]),
            is_system=bool(row["is_system"]),
        )
