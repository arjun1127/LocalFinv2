### Unlike most other SQL databases, SQLite does not have a separate server process. SQLite reads and writes directly to ordinary disk files

A complete SQL database with multiple tables, indices, triggers, and views, is contained in a single disk file. The database file format is cross-platform - you can freely copy a database between 32-bit and 64-bit systems or between big-endian and little-endian architectures.

---

One important architectural rule: an account has its own currency. We must never add ₹1,000 and ¥1,000 as though they represent the same monetary value.

### Implement the Money and Currency model

This is the foundation of all financial calculations.
Why do we need a dedicated Money model?
Consider:
amount = 1250.50


Python floating-point numbers can introduce precision errors.

For financial software, we'll use:
- int for stored minor units.
- Decimal for exact monetary input and calculations.
- ISO 4217 currency codes.
- Currency-specific decimal precision.
Examples:
Currency	Example	Stored amount
INR	₹1,250.50	125050
USD	$1,250.50	125050
JPY	¥1,250	1250
KWD	1.250 KWD	1250

---

### Financial data models
 we'll create three core models:
1. Account — bank accounts, cash, wallets and investment accounts.
2. Category — income and expense classifications.
3. Transaction — income, expenses and transfers between accounts.