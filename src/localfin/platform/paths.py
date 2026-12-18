# Why this matters: Linux applications should respect the XDG Base Directory Specification. We don't want database files, configuration files, or backups mixed into the source-code directory.
import os
from pathlib import Path

APP_NAME = "localfin"


def get_data_dir() -> Path:
    """Return the application data directory."""
    base = Path(
        os.environ.get(
            "XDG_DATA_HOME",
            Path.home() / ".local" / "share",
        )
    )
    return base / APP_NAME


def get_config_dir() -> Path:
    """Return the application configuration directory."""
    base = Path(
        os.environ.get(
            "XDG_CONFIG_HOME",
            Path.home() / ".config",
        )
    )
    return base / APP_NAME


def get_database_path() -> Path:
    return get_data_dir() / "finance.db"


def get_backup_dir() -> Path:
    return get_data_dir() / "backups"


def get_settings_path() -> Path:
    return get_config_dir() / "settings.json"


def initialize_directories() -> None:
    """Create required application directories."""
    directories = [
        get_data_dir(),
        get_config_dir(),
        get_backup_dir(),
    ]

    for directory in directories:
        directory.mkdir(parents=True, exist_ok=True)
