import sqlite3


def migration_1(connection: sqlite3.Connection) -> None:
    """Create the initial financial database schema."""

    connection.executescript(
        """
        BEGIN IMMEDIATE;
        CREATE TABLE accounts (
            id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            account_type TEXT NOT NULL
                CHECK (
                    account_type IN (
                        'cash',
                        'bank',
                        'wallet',
                        'investment'
                    )
                ),
            currency TEXT NOT NULL DEFAULT 'INR',
            opening_balance INTEGER NOT NULL DEFAULT 0,
            is_active INTEGER NOT NULL DEFAULT 1
                CHECK (is_active IN (0, 1)),
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );

        CREATE TABLE categories (
            id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            category_type TEXT NOT NULL
                CHECK (
                    category_type IN ('income', 'expense')
                ),
            is_system INTEGER NOT NULL DEFAULT 0,
            UNIQUE(name, category_type)
        );

        CREATE TABLE transactions (
            id TEXT PRIMARY KEY,

            account_id TEXT NOT NULL,
            category_id TEXT,

            transaction_type TEXT NOT NULL
                CHECK (
                    transaction_type IN (
                        'income',
                        'expense',
                        'transfer'
                    )
                ),

            amount INTEGER NOT NULL CHECK (amount > 0),

            currency TEXT NOT NULL DEFAULT 'INR',

            description TEXT NOT NULL DEFAULT '',

            transaction_date TEXT NOT NULL,

            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,

            FOREIGN KEY (account_id)
                REFERENCES accounts(id),

            FOREIGN KEY (category_id)
                REFERENCES categories(id)
                ON DELETE SET NULL
        );

        CREATE INDEX idx_transactions_date
            ON transactions(transaction_date);

        CREATE INDEX idx_transactions_account
            ON transactions(account_id);

        CREATE INDEX idx_transactions_category
            ON transactions(category_id);
        PRAGMA user_version = 1;
        COMMIT;
        """
    )


def migration_2(connection: sqlite3.Connection) -> None:
    """
    Add destination account support for transfers.

    Existing transfers cannot be migrated automatically because their
    destination account is unknown.
    """

    existing_transfers = connection.execute(
        """
        SELECT COUNT(*)
        FROM transactions
        WHERE transaction_type = 'transfer'
        """
    ).fetchone()[0]

    if existing_transfers:
        raise RuntimeError(
            "Migration 2 cannot proceed: existing transfer transactions "
            "need destination accounts assigned before migration."
        )

    connection.executescript(
        """
        BEGIN IMMEDIATE;

        ALTER TABLE transactions
        ADD COLUMN destination_account_id TEXT
        REFERENCES accounts(id) ON DELETE RESTRICT;

        CREATE INDEX IF NOT EXISTS idx_transactions_destination_account
        ON transactions(destination_account_id);

        CREATE TRIGGER IF NOT EXISTS validate_transaction_insert
        BEFORE INSERT ON transactions
        FOR EACH ROW
        WHEN (
            (
                NEW.transaction_type = 'transfer'
                AND (
                    NEW.destination_account_id IS NULL
                    OR NEW.destination_account_id = NEW.account_id
                    OR NEW.category_id IS NOT NULL
                )
            )
            OR
            (
                NEW.transaction_type != 'transfer'
                AND NEW.destination_account_id IS NOT NULL
            )
        )
        BEGIN
            SELECT RAISE(
                ABORT,
                'Invalid transfer account configuration'
            );
        END;

        CREATE TRIGGER IF NOT EXISTS validate_transaction_update
        BEFORE UPDATE OF
            account_id,
            category_id,
            transaction_type,
            destination_account_id
        ON transactions
        FOR EACH ROW
        WHEN (
            (
                NEW.transaction_type = 'transfer'
                AND (
                    NEW.destination_account_id IS NULL
                    OR NEW.destination_account_id = NEW.account_id
                    OR NEW.category_id IS NOT NULL
                )
            )
            OR
            (
                NEW.transaction_type != 'transfer'
                AND NEW.destination_account_id IS NOT NULL
            )
        )
        BEGIN
            SELECT RAISE(
                ABORT,
                'Invalid transfer account configuration'
            );
        END;

        PRAGMA user_version = 2;

        COMMIT;
        """
    )


def migration_3(connection: sqlite3.Connection) -> None:
    """Add transaction reversal links and append-only audit history."""

    connection.executescript(
        """
        BEGIN IMMEDIATE;

        ALTER TABLE transactions
        ADD COLUMN reversal_of_id TEXT
        REFERENCES transactions(id) ON DELETE RESTRICT;

        ALTER TABLE transactions
        ADD COLUMN corrects_transaction_id TEXT
        REFERENCES transactions(id) ON DELETE RESTRICT;

        CREATE UNIQUE INDEX IF NOT EXISTS
        idx_transactions_reversal_of_unique
        ON transactions(reversal_of_id)
        WHERE reversal_of_id IS NOT NULL;

        CREATE UNIQUE INDEX IF NOT EXISTS
        idx_transactions_corrects_unique
        ON transactions(corrects_transaction_id)
        WHERE corrects_transaction_id IS NOT NULL;

        CREATE TRIGGER IF NOT EXISTS validate_transaction_lineage_insert
        BEFORE INSERT ON transactions
        FOR EACH ROW
        WHEN
            (
                NEW.reversal_of_id IS NOT NULL
                AND NEW.corrects_transaction_id IS NOT NULL
            )
            OR NEW.reversal_of_id = NEW.id
            OR NEW.corrects_transaction_id = NEW.id
        BEGIN
            SELECT RAISE(
                ABORT,
                'Invalid transaction lineage configuration'
            );
        END;

        CREATE TRIGGER IF NOT EXISTS validate_transaction_lineage_update
        BEFORE UPDATE OF
            id,
            reversal_of_id,
            corrects_transaction_id
        ON transactions
        FOR EACH ROW
        WHEN
            (
                NEW.reversal_of_id IS NOT NULL
                AND NEW.corrects_transaction_id IS NOT NULL
            )
            OR NEW.reversal_of_id = NEW.id
            OR NEW.corrects_transaction_id = NEW.id
        BEGIN
            SELECT RAISE(
                ABORT,
                'Invalid transaction lineage configuration'
            );
        END;

        CREATE TABLE IF NOT EXISTS transaction_audit (
            id TEXT PRIMARY KEY,
            transaction_id TEXT NOT NULL,
            event_type TEXT NOT NULL
                CHECK (
                    event_type IN (
                        'created',
                        'reversed',
                        'corrected'
                    )
                ),
            related_transaction_id TEXT,
            reason TEXT,
            snapshot_json TEXT NOT NULL,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (transaction_id)
                REFERENCES transactions(id)
                ON DELETE RESTRICT,
            FOREIGN KEY (related_transaction_id)
                REFERENCES transactions(id)
                ON DELETE RESTRICT
        );

        CREATE INDEX IF NOT EXISTS idx_transaction_audit_transaction
            ON transaction_audit(transaction_id);

        CREATE INDEX IF NOT EXISTS idx_transaction_audit_related
            ON transaction_audit(related_transaction_id);

        CREATE TRIGGER IF NOT EXISTS prevent_transaction_audit_update
        BEFORE UPDATE ON transaction_audit
        FOR EACH ROW
        BEGIN
            SELECT RAISE(
                ABORT,
                'transaction_audit is append-only'
            );
        END;

        CREATE TRIGGER IF NOT EXISTS prevent_transaction_audit_delete
        BEFORE DELETE ON transaction_audit
        FOR EACH ROW
        BEGIN
            SELECT RAISE(
                ABORT,
                'transaction_audit is append-only'
            );
        END;

        PRAGMA user_version = 3;

        COMMIT;
        """
    )


def migration_4(connection: sqlite3.Connection) -> None:
    """Enforce transaction immutability and lock historical account/category fields."""

    connection.executescript(
        """
        BEGIN IMMEDIATE;

        -- Posted transactions cannot be updated.
        CREATE TRIGGER IF NOT EXISTS protect_transactions_update
        BEFORE UPDATE ON transactions
        FOR EACH ROW
        BEGIN
            SELECT RAISE(
                ABORT,
                'Posted transactions are immutable and cannot be updated'
            );
        END;

        -- Posted transactions cannot be deleted.
        CREATE TRIGGER IF NOT EXISTS protect_transactions_delete
        BEFORE DELETE ON transactions
        FOR EACH ROW
        BEGIN
            SELECT RAISE(
                ABORT,
                'Posted transactions cannot be deleted'
            );
        END;

        -- Opening balances and currency cannot change after transactions.
        CREATE TRIGGER IF NOT EXISTS protect_account_financial_history
        BEFORE UPDATE OF opening_balance, currency ON accounts
        FOR EACH ROW
        WHEN (
            NEW.opening_balance != OLD.opening_balance
            OR NEW.currency != OLD.currency
        )
        AND EXISTS (
            SELECT 1
            FROM transactions
            WHERE account_id = OLD.id
               OR destination_account_id = OLD.id
        )
        BEGIN
            SELECT RAISE(
                ABORT,
                'Account opening balance and currency are locked after transactions exist'
            );
        END;

        -- A category's classification cannot change after use.
        CREATE TRIGGER IF NOT EXISTS protect_category_type
        BEFORE UPDATE OF category_type ON categories
        FOR EACH ROW
        WHEN NEW.category_type != OLD.category_type
        AND EXISTS (
            SELECT 1
            FROM transactions
            WHERE category_id = OLD.id
        )
        BEGIN
            SELECT RAISE(
                ABORT,
                'Category type is locked after transactions exist'
            );
        END;

        PRAGMA user_version = 4;

        COMMIT;
        """
    )


CURRENT_VERSION = 4

MIGRATIONS = {
    1: migration_1,
    2: migration_2,
    3: migration_3,
    4: migration_4,
}


def run_migrations(connection: sqlite3.Connection) -> None:
    """Apply pending database migrations."""

    current_version = connection.execute("PRAGMA user_version").fetchone()[0]

    if current_version > CURRENT_VERSION:
        raise RuntimeError("Database was created by a newer version of LocalFin.")

    for version in range(
        current_version + 1,
        CURRENT_VERSION + 1,
    ):
        migration = MIGRATIONS.get(version)

        if migration is None:
            raise RuntimeError(f"Missing database migration: {version}")

        migration(connection)

        # connection.execute(
        #     f"PRAGMA user_version = {version}"
        # )
