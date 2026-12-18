# We'll use a context manager so every database connection is closed automatically, even if an exception occurs.

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager

from localfin.db.migrations import run_migrations
from localfin.platform.paths import (
    get_database_path,
    initialize_directories,
)


@contextmanager
def get_connection() -> Iterator[sqlite3.Connection]:
    """
    Provide a configured SQLite connection.

    Connections are automatically closed after use.
    Transactions are committed on success and rolled
    back when an exception occurs.
    """
    initialize_directories()

    db_path = get_database_path()

    connection = sqlite3.connect(
        db_path,
        timeout=5.0,
    )

    connection.row_factory = sqlite3.Row

    try:
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute("PRAGMA journal_mode = WAL")
        connection.execute("PRAGMA busy_timeout = 5000")

        yield connection

        connection.commit()

    except Exception:
        connection.rollback()
        raise

    finally:
        connection.close()


def get_database_info() -> dict:
    """Return basic database information."""
    with get_connection() as connection:
        version = connection.execute("PRAGMA user_version").fetchone()[0]

        return {
            "path": str(get_database_path()),
            "version": version,
            "sqlite_version": sqlite3.sqlite_version,
        }


def initialize_database() -> None:
    """Initialize the database and apply pending migrations."""

    with get_connection() as connection:
        run_migrations(connection)
