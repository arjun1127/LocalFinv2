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


def migration_5(connection: sqlite3.Connection) -> None:
    """Add income sources, schedules, occurrences and ledger references."""

    connection.executescript(
        """
        BEGIN IMMEDIATE;

        -- -----------------------------------------------------
        -- 1. Income sources
        -- -----------------------------------------------------

        CREATE TABLE income_sources (
            id TEXT PRIMARY KEY,

            name TEXT NOT NULL
                CHECK (length(trim(name)) > 0),

            source_type TEXT NOT NULL
                CHECK (
                    source_type IN (
                        'employment',
                        'freelance',
                        'business',
                        'rental',
                        'investment',
                        'pension',
                        'government',
                        'other'
                    )
                ),

            description TEXT NOT NULL DEFAULT '',

            is_active INTEGER NOT NULL DEFAULT 1
                CHECK (is_active IN (0, 1)),

            created_at TEXT NOT NULL
        );


        -- -----------------------------------------------------
        -- 2. Income schedules
        -- -----------------------------------------------------

        CREATE TABLE income_schedules (
            id TEXT PRIMARY KEY,

            income_source_id TEXT NOT NULL
                REFERENCES income_sources(id) ON DELETE RESTRICT,

            name TEXT NOT NULL
                CHECK (length(trim(name)) > 0),

            frequency TEXT NOT NULL
                CHECK (
                    frequency IN (
                        'once',
                        'weekly',
                        'monthly',
                        'yearly'
                    )
                ),

            interval_count INTEGER NOT NULL DEFAULT 1
                CHECK (interval_count > 0),

            expected_amount INTEGER NOT NULL
                CHECK (expected_amount > 0),

            currency TEXT NOT NULL
                CHECK (
                    currency IN (
                        'INR', 'USD', 'EUR', 'GBP', 'JPY',
                        'KRW', 'KWD', 'BHD', 'OMR', 'JOD',
                        'TND', 'VND', 'CLP'
                    )
                ),

            category_id TEXT NOT NULL
                REFERENCES categories(id) ON DELETE RESTRICT,

            receiving_account_id TEXT NOT NULL
                REFERENCES accounts(id) ON DELETE RESTRICT,

            start_date TEXT NOT NULL
                CHECK (
                    date(start_date) IS NOT NULL
                    AND date(start_date) = start_date
                ),

            end_date TEXT
                CHECK (
                    end_date IS NULL
                    OR (
                        date(end_date) IS NOT NULL
                        AND date(end_date) = end_date
                        AND end_date >= start_date
                    )
                ),

            is_active INTEGER NOT NULL DEFAULT 1
                CHECK (is_active IN (0, 1)),

            created_at TEXT NOT NULL,

            CHECK (
                frequency != 'once'
                OR interval_count = 1
            )
        );


        -- -----------------------------------------------------
        -- 3. Expected income occurrences
        -- -----------------------------------------------------

        CREATE TABLE income_occurrences (
            id TEXT PRIMARY KEY,

            schedule_id TEXT NOT NULL
                REFERENCES income_schedules(id) ON DELETE RESTRICT,

            due_date TEXT NOT NULL
                CHECK (
                    date(due_date) IS NOT NULL
                    AND date(due_date) = due_date
                ),

            expected_amount INTEGER NOT NULL
                CHECK (expected_amount > 0),

            currency TEXT NOT NULL
                CHECK (
                    currency IN (
                        'INR', 'USD', 'EUR', 'GBP', 'JPY',
                        'KRW', 'KWD', 'BHD', 'OMR', 'JOD',
                        'TND', 'VND', 'CLP'
                    )
                ),

            state TEXT NOT NULL DEFAULT 'open'
                CHECK (
                    state IN (
                        'open',
                        'skipped',
                        'cancelled'
                    )
                ),

            created_at TEXT NOT NULL,

            UNIQUE(schedule_id, due_date)
        );


        -- -----------------------------------------------------
        -- 4. Add income references to transactions
        -- -----------------------------------------------------

        ALTER TABLE transactions
        ADD COLUMN income_source_id TEXT
        REFERENCES income_sources(id) ON DELETE RESTRICT;

        ALTER TABLE transactions
        ADD COLUMN income_occurrence_id TEXT
        REFERENCES income_occurrences(id) ON DELETE RESTRICT;


        -- -----------------------------------------------------
        -- 5. Indexes
        -- -----------------------------------------------------

        CREATE INDEX idx_income_schedules_source
        ON income_schedules(income_source_id);

        CREATE INDEX idx_income_schedules_active
        ON income_schedules(is_active);

        CREATE INDEX idx_income_occurrences_due_date
        ON income_occurrences(due_date);

        CREATE INDEX idx_income_occurrences_schedule
        ON income_occurrences(schedule_id);

        CREATE INDEX idx_income_occurrences_state
        ON income_occurrences(state);

        CREATE INDEX idx_transactions_income_source
        ON transactions(income_source_id);

        CREATE INDEX idx_transactions_income_occurrence
        ON transactions(income_occurrence_id);


        -- -----------------------------------------------------
        -- 6. Validate income schedules
        -- -----------------------------------------------------

        CREATE TRIGGER validate_income_schedule_insert
        BEFORE INSERT ON income_schedules
        FOR EACH ROW
        WHEN
            NOT EXISTS (
                SELECT 1
                FROM categories
                WHERE id = NEW.category_id
                  AND category_type = 'income'
            )
            OR NOT EXISTS (
                SELECT 1
                FROM accounts
                WHERE id = NEW.receiving_account_id
                  AND currency = NEW.currency
                  AND is_active = 1
            )
            OR NOT EXISTS (
                SELECT 1
                FROM income_sources
                WHERE id = NEW.income_source_id
                  AND is_active = 1
            )
        BEGIN
            SELECT RAISE(
                ABORT,
                'Invalid income schedule references or currency'
            );
        END;


        CREATE TRIGGER validate_income_schedule_update
        BEFORE UPDATE ON income_schedules
        FOR EACH ROW
        WHEN
            NOT EXISTS (
                SELECT 1
                FROM categories
                WHERE id = NEW.category_id
                  AND category_type = 'income'
            )
            OR NOT EXISTS (
                SELECT 1
                FROM accounts
                WHERE id = NEW.receiving_account_id
                  AND currency = NEW.currency
            )
            OR NOT EXISTS (
                SELECT 1
                FROM income_sources
                WHERE id = NEW.income_source_id
            )
            OR (
                NEW.is_active = 1
                AND (
                    NOT EXISTS (
                        SELECT 1
                        FROM accounts
                        WHERE id = NEW.receiving_account_id
                          AND is_active = 1
                    )
                    OR NOT EXISTS (
                        SELECT 1
                        FROM income_sources
                        WHERE id = NEW.income_source_id
                          AND is_active = 1
                    )
                )
            )
            OR (
                NEW.currency != OLD.currency
                AND EXISTS (
                    SELECT 1
                    FROM income_occurrences
                    WHERE schedule_id = OLD.id
                )
            )
        BEGIN
            SELECT RAISE(
                ABORT,
                'Invalid income schedule update or currency change'
            );
        END;


        -- -----------------------------------------------------
        -- 7. Validate expected occurrences
        -- -----------------------------------------------------

        CREATE TRIGGER validate_income_occurrence_insert
        BEFORE INSERT ON income_occurrences
        FOR EACH ROW
        WHEN NOT EXISTS (
            SELECT 1
            FROM income_schedules AS s
            WHERE s.id = NEW.schedule_id
              AND s.currency = NEW.currency
              AND s.expected_amount = NEW.expected_amount
              AND NEW.due_date >= s.start_date
              AND (
                  s.end_date IS NULL
                  OR NEW.due_date <= s.end_date
              )
              AND (
                  s.frequency != 'once'
                  OR NEW.due_date = s.start_date
              )
        )
        BEGIN
            SELECT RAISE(
                ABORT,
                'Income occurrence does not match its schedule'
            );
        END;


        -- Preserve the historical expectation snapshot.
        -- Only the occurrence state may change.
        CREATE TRIGGER protect_income_occurrence_snapshot
        BEFORE UPDATE OF
            schedule_id,
            due_date,
            expected_amount,
            currency,
            created_at
        ON income_occurrences
        BEGIN
            SELECT RAISE(
                ABORT,
                'Income occurrence snapshots are immutable'
            );
        END;


        -- -----------------------------------------------------
        -- 8. Protect category/account references used by schedules
        -- -----------------------------------------------------

        CREATE TRIGGER protect_scheduled_income_category_type
        BEFORE UPDATE OF category_type ON categories
        FOR EACH ROW
        WHEN NEW.category_type != OLD.category_type
         AND EXISTS (
            SELECT 1
            FROM income_schedules
            WHERE category_id = OLD.id
         )
        BEGIN
            SELECT RAISE(
                ABORT,
                'Category type is locked by income schedules'
            );
        END;


        CREATE TRIGGER protect_scheduled_income_account_currency
        BEFORE UPDATE OF currency ON accounts
        FOR EACH ROW
        WHEN NEW.currency != OLD.currency
         AND EXISTS (
            SELECT 1
            FROM income_schedules
            WHERE receiving_account_id = OLD.id
         )
        BEGIN
            SELECT RAISE(
                ABORT,
                'Account currency is locked by income schedules'
            );
        END;


        -- -----------------------------------------------------
        -- 9. Validate income transaction links
        -- -----------------------------------------------------

        CREATE TRIGGER validate_income_transaction_insert
        BEFORE INSERT ON transactions
        FOR EACH ROW
        WHEN
            (
                NEW.transaction_type != 'income'
                AND (
                    NEW.income_source_id IS NOT NULL
                    OR NEW.income_occurrence_id IS NOT NULL
                )
            )
            OR (
                NEW.income_occurrence_id IS NOT NULL
                AND NOT EXISTS (
                    SELECT 1
                    FROM income_occurrences AS o
                    JOIN income_schedules AS s
                      ON s.id = o.schedule_id
                    WHERE o.id = NEW.income_occurrence_id
                      AND s.income_source_id = NEW.income_source_id
                      AND o.currency = NEW.currency
                      AND s.category_id = NEW.category_id
                )
            )
        BEGIN
            SELECT RAISE(
                ABORT,
                'Invalid income transaction references'
            );
        END;


        PRAGMA user_version = 5;

        COMMIT;
        """
    )


def migration_6(connection: sqlite3.Connection) -> None:
    """Add expense schedules, occurrences and ledger references."""

    connection.executescript(
        """
        BEGIN IMMEDIATE;

        -- -----------------------------------------------------
        -- 1. Expense schedules
        -- -----------------------------------------------------

        CREATE TABLE expense_schedules (
            id TEXT PRIMARY KEY,

            name TEXT NOT NULL
                CHECK (length(trim(name)) > 0),

            frequency TEXT NOT NULL
                CHECK (
                    frequency IN (
                        'once',
                        'weekly',
                        'monthly',
                        'yearly'
                    )
                ),

            interval_count INTEGER NOT NULL DEFAULT 1
                CHECK (interval_count > 0),

            expected_amount INTEGER NOT NULL
                CHECK (expected_amount > 0),

            currency TEXT NOT NULL
                CHECK (
                    currency IN (
                        'INR', 'USD', 'EUR', 'GBP', 'JPY',
                        'KRW', 'KWD', 'BHD', 'OMR', 'JOD',
                        'TND', 'VND', 'CLP'
                    )
                ),

            category_id TEXT NOT NULL
                REFERENCES categories(id) ON DELETE RESTRICT,

            paying_account_id TEXT NOT NULL
                REFERENCES accounts(id) ON DELETE RESTRICT,

            start_date TEXT NOT NULL
                CHECK (
                    date(start_date) IS NOT NULL
                    AND date(start_date) = start_date
                ),

            end_date TEXT
                CHECK (
                    end_date IS NULL
                    OR (
                        date(end_date) IS NOT NULL
                        AND date(end_date) = end_date
                        AND end_date >= start_date
                    )
                ),

            is_active INTEGER NOT NULL DEFAULT 1
                CHECK (is_active IN (0, 1)),

            created_at TEXT NOT NULL,

            CHECK (
                frequency != 'once'
                OR interval_count = 1
            )
        );


        -- -----------------------------------------------------
        -- 2. Expected expense occurrences
        -- -----------------------------------------------------

        CREATE TABLE expense_occurrences (
            id TEXT PRIMARY KEY,

            schedule_id TEXT NOT NULL
                REFERENCES expense_schedules(id) ON DELETE RESTRICT,

            due_date TEXT NOT NULL
                CHECK (
                    date(due_date) IS NOT NULL
                    AND date(due_date) = due_date
                ),

            expected_amount INTEGER NOT NULL
                CHECK (expected_amount > 0),

            currency TEXT NOT NULL
                CHECK (
                    currency IN (
                        'INR', 'USD', 'EUR', 'GBP', 'JPY',
                        'KRW', 'KWD', 'BHD', 'OMR', 'JOD',
                        'TND', 'VND', 'CLP'
                    )
                ),

            state TEXT NOT NULL DEFAULT 'open'
                CHECK (
                    state IN (
                        'open',
                        'skipped',
                        'cancelled'
                    )
                ),

            created_at TEXT NOT NULL,

            UNIQUE(schedule_id, due_date)
        );


        -- -----------------------------------------------------
        -- 3. Add expense reference to transactions
        -- -----------------------------------------------------

        ALTER TABLE transactions
        ADD COLUMN expense_occurrence_id TEXT
        REFERENCES expense_occurrences(id) ON DELETE RESTRICT;


        -- -----------------------------------------------------
        -- 4. Indexes
        -- -----------------------------------------------------

        CREATE INDEX idx_expense_schedules_category
        ON expense_schedules(category_id);

        CREATE INDEX idx_expense_schedules_account
        ON expense_schedules(paying_account_id);

        CREATE INDEX idx_expense_schedules_active
        ON expense_schedules(is_active);

        CREATE INDEX idx_expense_occurrences_due_date
        ON expense_occurrences(due_date);

        CREATE INDEX idx_expense_occurrences_schedule
        ON expense_occurrences(schedule_id);

        CREATE INDEX idx_expense_occurrences_state
        ON expense_occurrences(state);

        CREATE INDEX idx_transactions_expense_occurrence
        ON transactions(expense_occurrence_id);


        -- -----------------------------------------------------
        -- 5. Validate expense schedules
        -- -----------------------------------------------------

        CREATE TRIGGER validate_expense_schedule_insert
        BEFORE INSERT ON expense_schedules
        FOR EACH ROW
        WHEN
            NOT EXISTS (
                SELECT 1
                FROM categories
                WHERE id = NEW.category_id
                  AND category_type = 'expense'
            )
            OR NOT EXISTS (
                SELECT 1
                FROM accounts
                WHERE id = NEW.paying_account_id
                  AND currency = NEW.currency
                  AND is_active = 1
            )
        BEGIN
            SELECT RAISE(
                ABORT,
                'Invalid expense schedule references or currency'
            );
        END;


        CREATE TRIGGER validate_expense_schedule_update
        BEFORE UPDATE ON expense_schedules
        FOR EACH ROW
        WHEN
            NOT EXISTS (
                SELECT 1
                FROM categories
                WHERE id = NEW.category_id
                  AND category_type = 'expense'
            )
            OR NOT EXISTS (
                SELECT 1
                FROM accounts
                WHERE id = NEW.paying_account_id
                  AND currency = NEW.currency
            )
            OR (
                NEW.is_active = 1
                AND NOT EXISTS (
                    SELECT 1
                    FROM accounts
                    WHERE id = NEW.paying_account_id
                      AND is_active = 1
                )
            )
            OR (
                NEW.currency != OLD.currency
                AND EXISTS (
                    SELECT 1
                    FROM expense_occurrences
                    WHERE schedule_id = OLD.id
                )
            )
        BEGIN
            SELECT RAISE(
                ABORT,
                'Invalid expense schedule update or currency change'
            );
        END;


        -- -----------------------------------------------------
        -- 6. Validate expected occurrences
        -- -----------------------------------------------------

        CREATE TRIGGER validate_expense_occurrence_insert
        BEFORE INSERT ON expense_occurrences
        FOR EACH ROW
        WHEN NOT EXISTS (
            SELECT 1
            FROM expense_schedules AS s
            WHERE s.id = NEW.schedule_id
              AND s.currency = NEW.currency
              AND s.expected_amount = NEW.expected_amount
              AND NEW.due_date >= s.start_date
              AND (
                  s.end_date IS NULL
                  OR NEW.due_date <= s.end_date
              )
              AND (
                  s.frequency != 'once'
                  OR NEW.due_date = s.start_date
              )
        )
        BEGIN
            SELECT RAISE(
                ABORT,
                'Expense occurrence does not match its schedule'
            );
        END;


        -- Preserve the historical expectation snapshot.
        -- Only the occurrence state may change.
        CREATE TRIGGER protect_expense_occurrence_snapshot
        BEFORE UPDATE OF
            schedule_id,
            due_date,
            expected_amount,
            currency,
            created_at
        ON expense_occurrences
        BEGIN
            SELECT RAISE(
                ABORT,
                'Expense occurrence snapshots are immutable'
            );
        END;


        -- -----------------------------------------------------
        -- 7. Protect category/account references used by schedules
        -- -----------------------------------------------------

        CREATE TRIGGER protect_scheduled_expense_category_type
        BEFORE UPDATE OF category_type ON categories
        FOR EACH ROW
        WHEN NEW.category_type != OLD.category_type
         AND EXISTS (
            SELECT 1
            FROM expense_schedules
            WHERE category_id = OLD.id
         )
        BEGIN
            SELECT RAISE(
                ABORT,
                'Category type is locked by expense schedules'
            );
        END;


        CREATE TRIGGER protect_scheduled_expense_account_currency
        BEFORE UPDATE OF currency ON accounts
        FOR EACH ROW
        WHEN NEW.currency != OLD.currency
         AND EXISTS (
            SELECT 1
            FROM expense_schedules
            WHERE paying_account_id = OLD.id
         )
        BEGIN
            SELECT RAISE(
                ABORT,
                'Account currency is locked by expense schedules'
            );
        END;


        -- -----------------------------------------------------
        -- 8. Validate expense transaction links
        -- -----------------------------------------------------

        CREATE TRIGGER validate_expense_transaction_insert
        BEFORE INSERT ON transactions
        FOR EACH ROW
        WHEN
            (
                NEW.transaction_type != 'expense'
                AND NEW.expense_occurrence_id IS NOT NULL
            )
            OR (
                NEW.expense_occurrence_id IS NOT NULL
                AND NOT EXISTS (
                    SELECT 1
                    FROM expense_occurrences AS o
                    JOIN expense_schedules AS s
                      ON s.id = o.schedule_id
                    WHERE o.id = NEW.expense_occurrence_id
                      AND o.currency = NEW.currency
                      AND s.category_id = NEW.category_id
                )
            )
        BEGIN
            SELECT RAISE(
                ABORT,
                'Invalid expense transaction references'
            );
        END;


        PRAGMA user_version = 6;

        COMMIT;
        """
    )


def migration_7(connection: sqlite3.Connection) -> None:
    """Add debts, variable-rate history, flexible instalments and debt ledger links."""

    if connection.in_transaction:
        raise RuntimeError(
            "Migration 7 must run outside an active transaction so "
            "PRAGMA foreign_keys can be safely disabled during table rebuild."
        )

    had_foreign_keys = connection.execute("PRAGMA foreign_keys").fetchone()[0]
    connection.execute("PRAGMA foreign_keys = OFF")

    try:
        connection.executescript(
            """
            BEGIN IMMEDIATE;

            -- -----------------------------------------------------
            -- 1. Debt accounts
            -- -----------------------------------------------------

            CREATE TABLE debts (
                id TEXT PRIMARY KEY,

                name TEXT NOT NULL
                    CHECK (length(trim(name)) > 0),

                lender TEXT NOT NULL
                    CHECK (length(trim(lender)) > 0),

                debt_type TEXT NOT NULL
                    CHECK (
                        debt_type IN (
                            'personal_loan',
                            'credit_card',
                            'informal',
                            'education_loan',
                            'auto_loan',
                            'mortgage',
                            'other'
                        )
                    ),

                original_principal INTEGER NOT NULL
                    CHECK (original_principal > 0),

                opening_balance INTEGER NOT NULL DEFAULT 0
                    CHECK (
                        opening_balance >= 0
                        AND opening_balance <= original_principal
                    ),

                currency TEXT NOT NULL
                    CHECK (
                        currency IN (
                            'INR', 'USD', 'EUR', 'GBP', 'JPY',
                            'KRW', 'KWD', 'BHD', 'OMR', 'JOD',
                            'TND', 'VND', 'CLP'
                        )
                    ),

                interest_type TEXT NOT NULL
                    CHECK (
                        interest_type IN (
                            'none',
                            'fixed',
                            'variable'
                        )
                    ),

                annual_interest_rate_bps INTEGER NOT NULL DEFAULT 0
                    CHECK (
                        annual_interest_rate_bps >= 0
                        AND annual_interest_rate_bps <= 100000
                    ),

                start_date TEXT NOT NULL
                    CHECK (
                        date(start_date) IS NOT NULL
                        AND date(start_date) = start_date
                    ),

                maturity_date TEXT
                    CHECK (
                        maturity_date IS NULL
                        OR (
                            date(maturity_date) IS NOT NULL
                            AND date(maturity_date) = maturity_date
                            AND maturity_date >= start_date
                        )
                    ),

                default_account_id TEXT
                    REFERENCES accounts(id) ON DELETE RESTRICT,

                interest_category_id TEXT
                    REFERENCES categories(id) ON DELETE RESTRICT,

                status TEXT NOT NULL DEFAULT 'active'
                    CHECK (status IN ('active', 'closed')),

                notes TEXT NOT NULL DEFAULT '',

                created_at TEXT NOT NULL,

                CHECK (
                    interest_type != 'none'
                    OR annual_interest_rate_bps = 0
                )
            );


            -- -----------------------------------------------------
            -- 2. Variable / historical interest rates (append-only)
            -- -----------------------------------------------------

            CREATE TABLE debt_rate_history (
                id TEXT PRIMARY KEY,

                debt_id TEXT NOT NULL
                    REFERENCES debts(id) ON DELETE RESTRICT,

                effective_date TEXT NOT NULL
                    CHECK (
                        date(effective_date) IS NOT NULL
                        AND date(effective_date) = effective_date
                    ),

                annual_interest_rate_bps INTEGER NOT NULL
                    CHECK (
                        annual_interest_rate_bps >= 0
                        AND annual_interest_rate_bps <= 100000
                    ),

                notes TEXT NOT NULL DEFAULT '',

                created_at TEXT NOT NULL,

                UNIQUE(debt_id, effective_date)
            );


            -- -----------------------------------------------------
            -- 3. Flexible repayment schedule instalments
            -- -----------------------------------------------------

            CREATE TABLE debt_instalments (
                id TEXT PRIMARY KEY,

                debt_id TEXT NOT NULL
                    REFERENCES debts(id) ON DELETE RESTRICT,

                due_date TEXT NOT NULL
                    CHECK (
                        date(due_date) IS NOT NULL
                        AND date(due_date) = due_date
                    ),

                principal_due INTEGER NOT NULL DEFAULT 0
                    CHECK (principal_due >= 0),

                interest_due INTEGER NOT NULL DEFAULT 0
                    CHECK (interest_due >= 0),

                currency TEXT NOT NULL
                    CHECK (
                        currency IN (
                            'INR', 'USD', 'EUR', 'GBP', 'JPY',
                            'KRW', 'KWD', 'BHD', 'OMR', 'JOD',
                            'TND', 'VND', 'CLP'
                        )
                    ),

                state TEXT NOT NULL DEFAULT 'open'
                    CHECK (
                        state IN (
                            'open',
                            'waived',
                            'cancelled'
                        )
                    ),

                created_at TEXT NOT NULL,

                CHECK (principal_due + interest_due > 0),

                UNIQUE(debt_id, due_date)
            );


            -- -----------------------------------------------------
            -- 4. Rebuild transactions table to extend transaction_type
            --    CHECK constraint and add debt linkage columns
            -- -----------------------------------------------------

            CREATE TABLE transactions_new (
                id TEXT PRIMARY KEY,

                account_id TEXT NOT NULL,
                category_id TEXT,

                transaction_type TEXT NOT NULL
                    CHECK (
                        transaction_type IN (
                            'income',
                            'expense',
                            'transfer',
                            'loan_proceeds',
                            'debt_principal_repayment'
                        )
                    ),

                amount INTEGER NOT NULL CHECK (amount > 0),

                currency TEXT NOT NULL DEFAULT 'INR',

                description TEXT NOT NULL DEFAULT '',

                transaction_date TEXT NOT NULL,

                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,

                destination_account_id TEXT
                    REFERENCES accounts(id) ON DELETE RESTRICT,

                reversal_of_id TEXT
                    REFERENCES transactions(id) ON DELETE RESTRICT,

                corrects_transaction_id TEXT
                    REFERENCES transactions(id) ON DELETE RESTRICT,

                income_source_id TEXT
                    REFERENCES income_sources(id) ON DELETE RESTRICT,

                income_occurrence_id TEXT
                    REFERENCES income_occurrences(id) ON DELETE RESTRICT,

                expense_occurrence_id TEXT
                    REFERENCES expense_occurrences(id) ON DELETE RESTRICT,

                debt_id TEXT
                    REFERENCES debts(id) ON DELETE RESTRICT,

                debt_instalment_id TEXT
                    REFERENCES debt_instalments(id) ON DELETE RESTRICT,

                FOREIGN KEY (account_id)
                    REFERENCES accounts(id),

                FOREIGN KEY (category_id)
                    REFERENCES categories(id)
                    ON DELETE SET NULL
            );

            INSERT INTO transactions_new (
                id,
                account_id,
                category_id,
                transaction_type,
                amount,
                currency,
                description,
                transaction_date,
                created_at,
                destination_account_id,
                reversal_of_id,
                corrects_transaction_id,
                income_source_id,
                income_occurrence_id,
                expense_occurrence_id
            )
            SELECT
                id,
                account_id,
                category_id,
                transaction_type,
                amount,
                currency,
                description,
                transaction_date,
                created_at,
                destination_account_id,
                reversal_of_id,
                corrects_transaction_id,
                income_source_id,
                income_occurrence_id,
                expense_occurrence_id
            FROM transactions;

            DROP TRIGGER IF EXISTS protect_account_financial_history;
            DROP TRIGGER IF EXISTS protect_category_type;

            DROP TABLE transactions;

            ALTER TABLE transactions_new RENAME TO transactions;


            -- -----------------------------------------------------
            -- 5. Indexes (debt tables + all transactions indexes)
            -- -----------------------------------------------------

            CREATE INDEX idx_debts_status ON debts(status);
            CREATE INDEX idx_debts_currency ON debts(currency);
            CREATE INDEX idx_debts_type ON debts(debt_type);

            CREATE INDEX idx_debt_rate_history_debt
            ON debt_rate_history(debt_id);

            CREATE INDEX idx_debt_instalments_debt
            ON debt_instalments(debt_id);

            CREATE INDEX idx_debt_instalments_due_date
            ON debt_instalments(due_date);

            CREATE INDEX idx_debt_instalments_state
            ON debt_instalments(state);

            CREATE INDEX idx_transactions_date
            ON transactions(transaction_date);

            CREATE INDEX idx_transactions_account
            ON transactions(account_id);

            CREATE INDEX idx_transactions_category
            ON transactions(category_id);

            CREATE INDEX idx_transactions_destination_account
            ON transactions(destination_account_id);

            CREATE UNIQUE INDEX idx_transactions_reversal_of_unique
            ON transactions(reversal_of_id)
            WHERE reversal_of_id IS NOT NULL;

            CREATE UNIQUE INDEX idx_transactions_corrects_unique
            ON transactions(corrects_transaction_id)
            WHERE corrects_transaction_id IS NOT NULL;

            CREATE INDEX idx_transactions_income_source
            ON transactions(income_source_id);

            CREATE INDEX idx_transactions_income_occurrence
            ON transactions(income_occurrence_id);

            CREATE INDEX idx_transactions_expense_occurrence
            ON transactions(expense_occurrence_id);

            CREATE INDEX idx_transactions_debt
            ON transactions(debt_id);

            CREATE INDEX idx_transactions_debt_instalment
            ON transactions(debt_instalment_id);


            -- -----------------------------------------------------
            -- 6. Recreate existing transactions triggers
            -- -----------------------------------------------------

            CREATE TRIGGER validate_transaction_insert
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

            CREATE TRIGGER validate_transaction_update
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

            CREATE TRIGGER validate_transaction_lineage_insert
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

            CREATE TRIGGER validate_transaction_lineage_update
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

            CREATE TRIGGER protect_transactions_update
            BEFORE UPDATE ON transactions
            FOR EACH ROW
            BEGIN
                SELECT RAISE(
                    ABORT,
                    'Posted transactions are immutable and cannot be updated'
                );
            END;

            CREATE TRIGGER protect_transactions_delete
            BEFORE DELETE ON transactions
            FOR EACH ROW
            BEGIN
                SELECT RAISE(
                    ABORT,
                    'Posted transactions cannot be deleted'
                );
            END;

            CREATE TRIGGER protect_account_financial_history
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

            CREATE TRIGGER protect_category_type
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

            CREATE TRIGGER validate_income_transaction_insert
            BEFORE INSERT ON transactions
            FOR EACH ROW
            WHEN
                (
                    NEW.transaction_type != 'income'
                    AND (
                        NEW.income_source_id IS NOT NULL
                        OR NEW.income_occurrence_id IS NOT NULL
                    )
                )
                OR (
                    NEW.income_occurrence_id IS NOT NULL
                    AND NOT EXISTS (
                        SELECT 1
                        FROM income_occurrences AS o
                        JOIN income_schedules AS s
                          ON s.id = o.schedule_id
                        WHERE o.id = NEW.income_occurrence_id
                          AND s.income_source_id = NEW.income_source_id
                          AND o.currency = NEW.currency
                          AND s.category_id = NEW.category_id
                    )
                )
            BEGIN
                SELECT RAISE(
                    ABORT,
                    'Invalid income transaction references'
                );
            END;

            CREATE TRIGGER validate_expense_transaction_insert
            BEFORE INSERT ON transactions
            FOR EACH ROW
            WHEN
                (
                    NEW.transaction_type != 'expense'
                    AND NEW.expense_occurrence_id IS NOT NULL
                )
                OR (
                    NEW.expense_occurrence_id IS NOT NULL
                    AND NOT EXISTS (
                        SELECT 1
                        FROM expense_occurrences AS o
                        JOIN expense_schedules AS s
                          ON s.id = o.schedule_id
                        WHERE o.id = NEW.expense_occurrence_id
                          AND o.currency = NEW.currency
                          AND s.category_id = NEW.category_id
                    )
                )
            BEGIN
                SELECT RAISE(
                    ABORT,
                    'Invalid expense transaction references'
                );
            END;


            -- -----------------------------------------------------
            -- 7. Debt validation and integrity triggers
            -- -----------------------------------------------------

            CREATE TRIGGER validate_debt_insert
            BEFORE INSERT ON debts
            FOR EACH ROW
            WHEN
                (
                    NEW.default_account_id IS NOT NULL
                    AND NOT EXISTS (
                        SELECT 1
                        FROM accounts
                        WHERE id = NEW.default_account_id
                          AND currency = NEW.currency
                    )
                )
                OR (
                    NEW.interest_category_id IS NOT NULL
                    AND NOT EXISTS (
                        SELECT 1
                        FROM categories
                        WHERE id = NEW.interest_category_id
                          AND category_type = 'expense'
                    )
                )
            BEGIN
                SELECT RAISE(
                    ABORT,
                    'Invalid debt account or category reference'
                );
            END;

            CREATE TRIGGER validate_debt_update
            BEFORE UPDATE ON debts
            FOR EACH ROW
            WHEN
                (
                    NEW.default_account_id IS NOT NULL
                    AND NOT EXISTS (
                        SELECT 1
                        FROM accounts
                        WHERE id = NEW.default_account_id
                          AND currency = NEW.currency
                    )
                )
                OR (
                    NEW.interest_category_id IS NOT NULL
                    AND NOT EXISTS (
                        SELECT 1
                        FROM categories
                        WHERE id = NEW.interest_category_id
                          AND category_type = 'expense'
                    )
                )
                OR (
                    (
                        NEW.currency != OLD.currency
                        OR NEW.original_principal != OLD.original_principal
                        OR NEW.opening_balance != OLD.opening_balance
                        OR NEW.start_date != OLD.start_date
                    )
                    AND (
                        EXISTS (
                            SELECT 1
                            FROM transactions
                            WHERE debt_id = OLD.id
                        )
                        OR EXISTS (
                            SELECT 1
                            FROM debt_instalments
                            WHERE debt_id = OLD.id
                        )
                    )
                )
            BEGIN
                SELECT RAISE(
                    ABORT,
                    'Invalid debt update or locked historical terms'
                );
            END;

            CREATE TRIGGER protect_debt_account_currency
            BEFORE UPDATE OF currency ON accounts
            FOR EACH ROW
            WHEN NEW.currency != OLD.currency
             AND EXISTS (
                SELECT 1
                FROM debts
                WHERE default_account_id = OLD.id
             )
            BEGIN
                SELECT RAISE(
                    ABORT,
                    'Account currency is locked by debts'
                );
            END;

            CREATE TRIGGER protect_debt_category_type
            BEFORE UPDATE OF category_type ON categories
            FOR EACH ROW
            WHEN NEW.category_type != OLD.category_type
             AND EXISTS (
                SELECT 1
                FROM debts
                WHERE interest_category_id = OLD.id
             )
            BEGIN
                SELECT RAISE(
                    ABORT,
                    'Category type is locked by debts'
                );
            END;

            CREATE TRIGGER validate_debt_rate_insert
            BEFORE INSERT ON debt_rate_history
            FOR EACH ROW
            WHEN NOT EXISTS (
                SELECT 1
                FROM debts AS d
                WHERE d.id = NEW.debt_id
                  AND NEW.effective_date >= d.start_date
                  AND (
                      d.interest_type != 'none'
                      OR NEW.annual_interest_rate_bps = 0
                  )
            )
            BEGIN
                SELECT RAISE(
                    ABORT,
                    'Invalid debt interest rate history entry'
                );
            END;

            CREATE TRIGGER prevent_debt_rate_history_update
            BEFORE UPDATE ON debt_rate_history
            FOR EACH ROW
            BEGIN
                SELECT RAISE(
                    ABORT,
                    'debt_rate_history is append-only'
                );
            END;

            CREATE TRIGGER prevent_debt_rate_history_delete
            BEFORE DELETE ON debt_rate_history
            FOR EACH ROW
            BEGIN
                SELECT RAISE(
                    ABORT,
                    'debt_rate_history is append-only'
                );
            END;

            CREATE TRIGGER validate_debt_instalment_insert
            BEFORE INSERT ON debt_instalments
            FOR EACH ROW
            WHEN NOT EXISTS (
                SELECT 1
                FROM debts AS d
                WHERE d.id = NEW.debt_id
                  AND d.currency = NEW.currency
                  AND NEW.due_date >= d.start_date
                  AND (
                      d.interest_type != 'none'
                      OR NEW.interest_due = 0
                  )
            )
            BEGIN
                SELECT RAISE(
                    ABORT,
                    'Debt instalment does not match its debt'
                );
            END;

            CREATE TRIGGER protect_debt_instalment_snapshot
            BEFORE UPDATE OF
                debt_id,
                due_date,
                principal_due,
                interest_due,
                currency,
                created_at
            ON debt_instalments
            BEGIN
                SELECT RAISE(
                    ABORT,
                    'Debt instalment snapshots are immutable'
                );
            END;

            CREATE TRIGGER validate_debt_transaction_insert
            BEFORE INSERT ON transactions
            FOR EACH ROW
            WHEN
                (
                    NEW.transaction_type = 'loan_proceeds'
                    AND (
                        NEW.debt_id IS NULL
                        OR NEW.debt_instalment_id IS NOT NULL
                        OR NEW.category_id IS NOT NULL
                        OR NEW.destination_account_id IS NOT NULL
                        OR NOT EXISTS (
                            SELECT 1
                            FROM debts AS d
                            WHERE d.id = NEW.debt_id
                              AND d.currency = NEW.currency
                        )
                    )
                )
                OR (
                    NEW.transaction_type = 'debt_principal_repayment'
                    AND (
                        NEW.debt_id IS NULL
                        OR NEW.category_id IS NOT NULL
                        OR NEW.destination_account_id IS NOT NULL
                        OR NOT EXISTS (
                            SELECT 1
                            FROM debts AS d
                            WHERE d.id = NEW.debt_id
                              AND d.currency = NEW.currency
                        )
                        OR (
                            NEW.debt_instalment_id IS NOT NULL
                            AND NOT EXISTS (
                                SELECT 1
                                FROM debt_instalments AS i
                                WHERE i.id = NEW.debt_instalment_id
                                  AND i.debt_id = NEW.debt_id
                                  AND i.currency = NEW.currency
                            )
                        )
                    )
                )
                OR (
                    NEW.transaction_type = 'expense'
                    AND NEW.debt_id IS NOT NULL
                    AND (
                        NEW.expense_occurrence_id IS NOT NULL
                        OR NEW.category_id IS NULL
                        OR NOT EXISTS (
                            SELECT 1
                            FROM debts AS d
                            WHERE d.id = NEW.debt_id
                              AND d.currency = NEW.currency
                        )
                        OR (
                            NEW.debt_instalment_id IS NOT NULL
                            AND NOT EXISTS (
                                SELECT 1
                                FROM debt_instalments AS i
                                WHERE i.id = NEW.debt_instalment_id
                                  AND i.debt_id = NEW.debt_id
                                  AND i.currency = NEW.currency
                            )
                        )
                    )
                )
                OR (
                    NEW.transaction_type = 'expense'
                    AND NEW.debt_id IS NULL
                    AND NEW.debt_instalment_id IS NOT NULL
                )
                OR (
                    NEW.transaction_type IN ('income', 'transfer')
                    AND (
                        NEW.debt_id IS NOT NULL
                        OR NEW.debt_instalment_id IS NOT NULL
                    )
                )
            BEGIN
                SELECT RAISE(
                    ABORT,
                    'Invalid debt transaction references'
                );
            END;


            PRAGMA user_version = 7;

            COMMIT;
            """
        )
    except BaseException:
        if connection.in_transaction:
            connection.rollback()
        raise
    finally:
        if had_foreign_keys:
            connection.execute("PRAGMA foreign_keys = ON")


CURRENT_VERSION = 7

MIGRATIONS = {
    1: migration_1,
    2: migration_2,
    3: migration_3,
    4: migration_4,
    5: migration_5,
    6: migration_6,
    7: migration_7,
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
