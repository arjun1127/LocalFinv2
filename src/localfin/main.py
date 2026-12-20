"""LocalFin application entry point."""

from localfin.db.database import (
    get_database_info,
    initialize_database,
)


def main() -> None:
    """Initialize LocalFin and verify its local database."""
    initialize_database()
    database_info = get_database_info()

    print("LocalFin initialized successfully.")
    print(f"Database: {database_info['path']}")
    print(f"Schema version: {database_info['version']}")
