# LocalFin

### Personal Finance Intelligence & Planning System

**A local-first, privacy-focused, open-source personal finance manager for Linux.**

<p align="center">
  <strong>Understand your money. Plan your future. Take control of your finances.</strong>
</p>

---

## 1. Overview

LocalFin is an offline-first personal finance management and planning application designed to help individuals understand, organize, analyze, and improve their financial situation.

Unlike conventional expense trackers that primarily record transactions, LocalFin aims to provide a comprehensive picture of an individual's financial life.

It combines financial tracking, cash-flow analysis, debt and commitment management, savings planning, net-worth tracking, country-aware financial benchmarks, and investment education into a single desktop application.

The application runs entirely on the user's machine. Financial records are stored locally using SQLite, with no mandatory cloud accounts, external APIs, or third-party financial data services.

LocalFin is designed around three principles:

- **Financial clarity:** Understand where money comes from, where it goes, and what financial obligations exist.
- **Financial intelligence:** Analyze financial behavior, identify risks, and provide actionable recommendations.
- **Financial independence:** Help users build savings, manage debt, plan investments, and make better everyday financial decisions.

## 2. Core Objectives

LocalFin should answer five fundamental questions:

1. What is my current financial situation?
2. Where does my money come from, and where does it go?
3. What financial obligations do I currently have?
4. How much money can I safely save, spend, or invest?
5. What actions should I take to improve my financial position?

The application should transform financial records into understandable insights and practical monthly and daily plans.

## 3. Core Features

### 3.1 Financial Overview — Dashboard

The dashboard is the central page of LocalFin.

It should provide an immediate overview of the user's financial situation without requiring navigation through multiple screens.

**Key financial indicators:**

| Metric | Description |
|---|---|
| Total Income | Total earnings during the selected period |
| Total Expenses | Total spending during the selected period |
| Net Cash Flow | Income minus expenses |
| Savings Rate | Percentage of income retained |
| Total Assets | Cash, bank balances and investments |
| Total Liabilities | Outstanding loans and other debts |
| Net Worth | Total assets minus liabilities |
| Monthly Commitments | Recurring and scheduled obligations |
| Emergency Fund | Available emergency savings |
| Emergency Runway | Number of months existing reserves can cover essential expenses |
| Available Balance | Money currently available across tracked accounts |
| Daily Safe-to-Spend | Estimated amount available for discretionary spending without breaking financial goals |

**Dashboard visualizations:**

- Income versus expenses.
- Monthly spending breakdown.
- Essential expenses versus discretionary expenses.
- Income source distribution.
- Debt repayment progress.
- Savings and net-worth trends.
- Investment allocation.

The dashboard should prioritize clarity over excessive charts and numerical information.

### 3.2 Income Management

Manage all sources of income in one place.

**Recurring income:**

- Monthly salary.
- Part-time employment.
- Freelancing.
- Business income.
- Rental income.
- Interest income.
- Other recurring earnings.

Each income source should support:

- Source name.
- Income category.
- Expected amount.
- Frequency.
- Expected payment date.
- Actual received amount.
- Account receiving the payment.
- Active or inactive status.

**One-time payments and windfalls:**

Users should be able to record payments that are not part of their regular income.

Examples:

- Annual bonuses.
- Performance bonuses.
- Gifts.
- Refunds.
- Tax refunds.
- One-time freelance payments.
- Interest-free loans received.
- Financial assistance from family.

An important distinction must be maintained:

A bonus is income. A loan received is cash received accompanied by a liability. They must never be treated identically in financial calculations.

One-time payments should be classified correctly so they do not artificially inflate recurring monthly earnings.

### 3.3 Expense Management

Provide an intuitive way to record and analyze daily expenses.

**Expense categories:**

- Housing and rent.
- Food and groceries.
- Restaurants and entertainment.
- Transportation.
- Healthcare.
- Education.
- Shopping.
- Utilities.
- Communication.
- Travel.
- Subscriptions.
- Personal expenses.
- Other expenses.

Users should be able to create custom categories.

**Transaction management:**

Each transaction should support:

- Amount.
- Currency.
- Transaction date.
- Category.
- Payment account.
- Description.
- Notes.
- Tags.
- Recurring or one-time classification.

**Spending analysis:**

- Daily spending.
- Weekly spending.
- Monthly spending.
- Category-wise spending.
- Merchant-wise spending.
- Spending trends.
- Comparison with previous months.
- Budget versus actual expenditure.

The application should identify unusual spending patterns and categories where expenses are increasing.

### 3.4 Commitments and Financial Obligations

A comprehensive commitment management system is essential.

Users should know exactly how much money is already committed to future payments.

**Commitment categories:**

- Rent.
- Electricity and utilities.
- Internet and mobile bills.
- Insurance.
- Education fees.
- Loan repayments.
- Subscriptions.
- Credit card payments.
- Other recurring obligations.

Each commitment should include:

- Commitment name.
- Amount.
- Frequency.
- Due date.
- Start date.
- End date, if applicable.
- Payment account.
- Status.
- Reminder preferences.

**Subscription management:**

Track all active subscriptions.

Examples:

- Netflix.
- Spotify.
- Cloud storage.
- Software subscriptions.
- Memberships.

Display:

- Monthly subscription cost.
- Annualized subscription cost.
- Upcoming renewal dates.
- Total subscription expenditure.
- Inactive or unused subscriptions.

The application should identify opportunities to reduce recurring expenditure.

### 3.5 Debt and Payback Management

Track all outstanding financial obligations.

This includes:

- Interest-free loans.
- Personal loans.
- Borrowed money from friends or family.
- Credit card outstanding balances.
- Education loans.
- Other liabilities.

Each debt should support:

- Original borrowed amount.
- Outstanding amount.
- Interest rate.
- Lender.
- Borrowing date.
- Repayment deadline.
- Monthly repayment amount.
- Repayment history.
- Remaining balance.

**Debt intelligence:**

- Total outstanding debt.
- Upcoming repayments.
- Debt-to-income ratio.
- Monthly debt obligations.
- Repayment progress.
- Estimated debt-free date.
- Interest cost projections where applicable.

The system should support interest-free loans separately from interest-bearing loans.

### 3.6 Country-Aware Financial Intelligence

LocalFin should support multiple countries and their respective financial systems.

During initial setup, users select their country and preferred currency.

Country selection should determine:

- Default currency.
- Currency formatting.
- Currency precision.
- Financial benchmarks.
- Relevant savings instruments.
- Investment account types.
- Tax-related informational references.
- Country-specific financial terminology.

**Initial country support:**

| Country | Currency | Relevant financial instruments |
|---|---|---|
| India | INR | FD, RD, PPF, EPF, NPS, mutual funds |
| Japan | JPY | NISA, iDeCo, bank deposits, investment trusts |
| United States | USD | HYSA, 401(k), IRA, ETFs |
| United Kingdom | GBP | Cash ISA, Stocks and Shares ISA, workplace pensions |

Country profiles should be stored as editable JSON files.

Example:

`data/country_profiles/IN.json`

```json
{
  "country": "India",
  "currency": "INR",
  "symbol": "₹",
  "minor_unit_exponent": 2,
  "benchmarks": {
    "ideal_savings_rate_pct": 25,
    "emergency_fund_months": 6,
    "max_debt_to_income_pct": 30
  },
  "investment_accounts": [
    "PPF",
    "EPF",
    "NPS"
  ],
  "investment_categories": [
    "Fixed Deposits",
    "Debt Mutual Funds",
    "Equity Mutual Funds",
    "Index Funds"
  ]
}
```

Benchmarks should be treated as configurable guidelines, not universal financial laws.

Each profile should include its source references, review date, applicable population, and assumptions.

Users should also be able to override their default currency.

### 3.7 Financial Health Analyzer

The financial analyzer evaluates the user's financial situation using actual records from the database.

It should generate a financial health report based on multiple indicators.

**Analysis dimensions:**

1. Income stability.
2. Savings performance.
3. Expense management.
4. Debt burden.
5. Emergency preparedness.
6. Net-worth growth.
7. Investment allocation.
8. Monthly cash-flow stability.

**Example analysis:**

> Your current savings rate is 12%. Your configured country benchmark is 25%. Your essential expenses account for a significant portion of your monthly income. Consider reducing discretionary spending and prioritizing emergency savings.

The application should explain why a particular assessment was generated.

Financial health scores must be transparent and explainable rather than arbitrary.

### 3.8 Emergency Fund Planner

Help users establish and maintain an emergency fund.

Features:

- Current emergency savings.
- Monthly essential expenditure.
- Recommended emergency fund target.
- Current emergency fund coverage.
- Monthly savings requirement.
- Estimated completion date.

Example:

If essential monthly expenses are ₹25,000 and the target is six months:

Emergency fund target = ₹1,50,000.

The system should calculate how much the user needs to save monthly to achieve that target.

### 3.9 Savings and Budget Planner

Allow users to establish monthly financial goals.

Examples:

- Save 20% of monthly income.
- Build an emergency fund.
- Save for relocation.
- Save for a vehicle.
- Save for education.
- Prepare for travel.
- Reduce unnecessary subscriptions.

Features:

- Monthly savings targets.
- Category budgets.
- Budget-versus-actual analysis.
- Goal completion tracking.
- Projected savings.
- Goal deadlines.

Users should be able to create multiple financial goals with different priorities.

### 3.10 Daily Safe-to-Spend Advisor

One of LocalFin's most important features.

Instead of simply displaying account balances, the application should calculate how much money the user can reasonably spend without compromising their financial goals.

The calculation should consider:

- Available liquid funds.
- Expected income.
- Remaining essential expenses.
- Upcoming commitments.
- Debt repayments.
- Savings targets.
- Remaining days in the planning period.

Example:

> You have ₹18,000 available for discretionary spending this month. Your recommended daily allowance is ₹600.

The calculation must be transparent and distinguish spendable money from money reserved for future obligations.

The user should be able to adjust the planning period and savings priorities.

### 3.11 Investment Planning and Advisor

LocalFin should provide a country-aware investment education and planning module.

The advisor should consider:

- Country of residence.
- Available investment instruments.
- Monthly income.
- Essential expenses.
- Existing debt.
- Emergency savings.
- Investment horizon.
- Risk tolerance.
- Financial goals.
- Available monthly surplus.

**Investment planning features:**

- Investment allocation suggestions.
- Conservative, moderate and aggressive risk profiles.
- Monthly investment planning.
- Investment diversification analysis.
- Emergency savings prioritization.
- Debt repayment versus investing comparisons.
- Country-specific investment account information.
- Investment goal projections.

**Example:**

> Your emergency fund currently covers approximately two months of essential expenses. Before increasing your equity allocation, consider prioritizing emergency savings.

The advisor should be rule-based initially, with transparent calculations and editable country profiles.

Investment recommendations must be educational, explain their assumptions, and clearly communicate risks. They must not claim to predict returns or guarantee profits.

Country-specific tax and investment rules should include source references and review dates.

LocalFin is not a licensed financial advisory service. Users should independently verify investment, tax, and regulatory decisions.

### 3.12 Net Worth Tracker

Track changes in financial position over time.

**Assets:**

- Cash.
- Bank balances.
- Savings accounts.
- Fixed deposits.
- Investments.
- Other assets.

**Liabilities:**

- Personal loans.
- Credit card debt.
- Education loans.
- Interest-free loans.
- Other outstanding obligations.

Net worth:

`Net Worth = Total Assets - Total Liabilities`

Features:

- Monthly net-worth snapshots.
- Historical net-worth chart.
- Asset distribution.
- Liability distribution.
- Month-over-month comparison.
- Financial progress tracking.

Users should be able to record valuations manually.

### 3.13 Data Import, Export and Backup

Financial data belongs to the user.

LocalFin should make it easy to retrieve and back up all information.

Features:

- CSV transaction import.
- CSV transaction export.
- Database backup.
- Database restoration.
- Automatic backup scheduling.
- Manual backup creation.
- Backup history.
- Data validation during imports.

SQLite database backups should use SQLite's backup API or another transaction-safe approach rather than blindly copying an actively written database file.

### 3.14 Privacy and Security

Privacy is a fundamental architectural requirement.

LocalFin should:

- Operate without mandatory internet connectivity.
- Store financial records locally.
- Avoid telemetry by default.
- Avoid third-party analytics.
- Never transmit financial information without explicit user consent.
- Support optional application locking.
- Support encrypted backups.
- Consider full database encryption as an optional future capability.

A PIN-only lock should not be presented as database encryption.

---

## 4. User Interface and Design Philosophy

LocalFin should have a simple, modern, minimal desktop interface.

The application should use a single main window with a left navigation sidebar and a central content area.

Avoid excessive navigation, nested dialogs, complicated forms, and unnecessary visual elements.

### Proposed Interface

```text
┌─────────────────────────────────────────────────────────────┐
│ LocalFin                              Search     Settings   │
├──────────────┬──────────────────────────────────────────────┤
│              │                                              │
│ OVERVIEW     │  Financial Overview                           │
│              │  December 2026                                │
│ Transactions │                                              │
│ Income       │  ┌──────────┐ ┌──────────┐ ┌──────────┐      │
│ Commitments  │  │ Income   │ │ Expenses │ │ Savings  │      │
│ Debts        │  │          │ │          │ │ Rate     │      │
│ Investments  │  └──────────┘ └──────────┘ └──────────┘      │
│ Net Worth    │                                              │
│              │  ┌────────────────────┐ ┌─────────────────┐   │
│ PLANNING     │  │ Income vs Expense  │ │ Safe to Spend   │   │
│              │  │                    │ │                 │   │
│ Budget       │  │    Chart           │ │ Daily Allowance │   │
│ Goals        │  │                    │ │                 │   │
│ Advisor      │  └────────────────────┘ └─────────────────┘   │
│              │                                              │
│ SYSTEM       │  ┌────────────────────┐ ┌─────────────────┐   │
│              │  │ Spending Breakdown │ │ Upcoming Bills  │   │
│ Settings     │  │                    │ │                 │   │
│ Data         │  └────────────────────┘ └─────────────────┘   │
│              │                                              │
└──────────────┴──────────────────────────────────────────────┘
```

### Design Guidelines

- Single-window application.
- Left navigation sidebar.
- Minimal and consistent typography.
- Clean dashboard cards.
- Dark and light themes.
- Consistent spacing and alignment.
- Simple charts and progress indicators.
- Keyboard-friendly navigation.
- Responsive layouts within the desktop window.
- Accessible contrast and readable text.

The interface should prioritize important financial information over decorative elements.

---

## 5. Technology Stack

| Component | Technology |
|---|---|
| Programming language | Python 3.12+ |
| Desktop framework | PySide6 6.12.x |
| Database | SQLite3 |
| Package management | uv 0.13.x |
| Charts | PyQtGraph |
| Data validation | Pydantic (where appropriate) |
| Data models | Python dataclasses |
| Testing | pytest |
| Linting and formatting | Ruff |
| Configuration | JSON |
| Build backend | uv_build |

### Why this stack?

**Python:** Provides a maintainable foundation for financial calculations, data processing, analytics, and future intelligent features.

**PySide6:** Provides a mature Qt-based desktop framework with native desktop capabilities.

**SQLite:** Provides reliable local persistence without requiring a database server.

**uv:** Simplifies dependency management, environment setup, and reproducible development.

**PyQtGraph:** Provides efficient financial visualizations without requiring a web-based frontend.

---

## 6. System Architecture

LocalFin will follow a layered architecture.

The UI, application services, financial engine, and database layer must remain independent.

### High-Level Architecture

```text
                   LOCALFIN APPLICATION
                            │
             ┌──────────────┴──────────────┐
             │                             │
       Presentation Layer            UI Components
             │                             │
             └──────────────┬──────────────┘
                            │
                   Application Services
                            │
              ┌─────────────┼──────────────┐
              │             │              │
         Transaction     Planning       Reporting
          Service        Service         Service
              │             │              │
              └─────────────┼──────────────┘
                            │
                     Financial Core
                            │
              ┌─────────────┼──────────────┐
              │             │              │
           Analyzer      Advisor       Calculators
              │             │              │
              └─────────────┼──────────────┘
                            │
                      Repository Layer
                            │
                         SQLite
                            │
                   Local Finance Database
```

### Architectural Principles

1. UI components must never execute SQL directly.
2. Financial calculations must be independent of the UI.
3. Database access must happen through repositories.
4. Financial rules must be independently testable.
5. Country profiles must be separated from application logic.
6. Every schema modification must use a database migration.
7. Monetary calculations must use integer minor units or exact decimal arithmetic, never binary floating-point arithmetic.
8. Transfers must not be counted as income or expenses.
9. Loan proceeds must be classified separately from earnings.
10. Financial recommendations must explain their calculations and assumptions.

---

## 7. Project Structure

```text
localFin/
│
├── pyproject.toml
├── uv.lock
├── README.md
├── LICENSE
├── .gitignore
│
├── data/
│   └── country_profiles/
│       ├── IN.json
│       ├── JP.json
│       ├── US.json
│       └── GB.json
│
├── assets/
│   └── icons/
│
├── docs/
│   ├── ARCHITECTURE.md
│   ├── DATABASE_SCHEMA.md
│   ├── FINANCIAL_RULES.md
│   └── CONTRIBUTING.md
│
├── src/
│   └── localfin/
│       │
│       ├── __init__.py
│       ├── main.py
│       │
│       ├── platform/
│       │   ├── paths.py
│       │   ├── system.py
│       │   └── desktop.py
│       │
│       ├── core/
│       │   ├── models.py
│       │   ├── money.py
│       │   ├── analyzer.py
│       │   ├── advisor.py
│       │   ├── calculations.py
│       │   └── validators.py
│       │
│       ├── db/
│       │   ├── database.py
│       │   ├── migrations.py
│       │   ├── repositories/
│       │   └── queries.py
│       │
│       ├── services/
│       │   ├── account_service.py
│       │   ├── transaction_service.py
│       │   ├── income_service.py
│       │   ├── expense_service.py
│       │   ├── commitment_service.py
│       │   ├── debt_service.py
│       │   ├── budget_service.py
│       │   ├── investment_service.py
│       │   ├── reporting_service.py
│       │   └── profile_service.py
│       │
│       ├── planning/
│       │   ├── daily_budget.py
│       │   ├── savings_planner.py
│       │   ├── emergency_fund.py
│       │   └── investment_planner.py
│       │
│       └── ui/
│           ├── main_window.py
│           ├── pages/
│           ├── widgets/
│           ├── dialogs/
│           └── styles/
│
└── tests/
    ├── conftest.py
    ├── test_database.py
    ├── test_money.py
    ├── test_transactions.py
    ├── test_analyzer.py
    ├── test_advisor.py
    └── test_planning.py
```

This is the target architecture. Modules will be introduced incrementally as their functionality is implemented.

---

## 8. Database Design

SQLite will be the primary source of truth.

The database should use normalized relational tables and appropriate foreign-key constraints.

### Core entities

| Entity | Responsibility |
|---|---|
| Accounts | Bank accounts, cash, wallets and investment accounts |
| Categories | Income and expense classifications |
| Transactions | Financial transactions |
| Transaction Splits | Transactions divided across multiple categories |
| Income Sources | Recurring income definitions |
| Commitments | Recurring financial obligations |
| Subscriptions | Subscription information |
| Debts | Borrowed money and outstanding liabilities |
| Debt Repayments | Individual repayment records |
| Budgets | Monthly and category budgets |
| Financial Goals | Savings and financial targets |
| Assets | Assets and investment holdings |
| Net Worth Snapshots | Historical financial position |
| Investment Plans | Suggested allocations and planning assumptions |
| Country Profiles | Country-specific financial configuration |
| Reminders | Upcoming financial obligations |

### Important database considerations

- Store money using integer minor units with an associated currency.
- Do not assume all currencies have two decimal places.
- Store transaction timestamps and dates consistently.
- Maintain transaction history.
- Avoid deleting historical financial records when they are referenced elsewhere.
- Use database transactions for operations affecting multiple accounts.
- Maintain schema migrations.
- Provide backup and restoration functionality.

### Financial transaction classification

LocalFin must distinguish between:

- Income.
- Expenses.
- Transfers.
- Loan proceeds.
- Loan repayments.
- Investment contributions.
- Investment withdrawals.
- Asset purchases.

This distinction is essential for accurate financial reporting.

For example, transferring ₹10,000 from a savings account to another bank account must not increase income or expenses.

Similarly, investing ₹10,000 should not automatically be treated as consumption expenditure.

---

## 9. Financial Intelligence Engine

The financial engine is the most important part of LocalFin.

It converts raw financial records into useful information.

### Key calculations

**Net Cash Flow**

`Net Cash Flow = Income - Expenses`

**Savings Rate**

`Savings Rate = (Income - Expenses) / Income × 100`

The application must clearly define how investment contributions, transfers, debt principal repayments, and one-time receipts affect each reported metric.

**Net Worth**

`Net Worth = Total Assets - Total Liabilities`

**Debt-to-Income Ratio**

`DTI = Monthly Debt Payments / Gross Monthly Income × 100`

**Emergency Fund Coverage**

`Coverage = Available Emergency Savings / Monthly Essential Expenses`

**Daily Safe-to-Spend**

Calculated from available liquid funds after accounting for reserved commitments, planned savings, and expected expenses over the remaining planning period.

All calculations should have documented definitions and independently tested implementations.

---

## 10. Country-Aware Advisor Architecture

Country-specific financial rules must be stored separately from the calculation engine.

```text
country_profiles/
    │
    ├── IN.json
    ├── JP.json
    ├── US.json
    └── GB.json
```

The advisor will:

1. Load the selected country profile.
2. Retrieve relevant financial data from SQLite.
3. Calculate financial indicators.
4. Compare results against configured benchmarks.
5. Evaluate financial goals and priorities.
6. Generate recommendations.
7. Explain the reasons behind each recommendation.

The first implementation will be deterministic and rule-based.

This is intentional: recommendations must be reproducible, transparent, and testable.

Future versions may introduce optional local AI for conversational explanations and financial report generation, without making an external AI service mandatory.

---

## 11. Privacy-First Ubuntu Integration

LocalFin should follow Linux desktop conventions.

### User data locations

**Application data:**

`~/.local/share/localfin/`

Contains:

- finance.db
- backups/
- imported/
- exports/

**Application configuration:**

`~/.config/localfin/`

Contains:

- settings.json
- preferences.json

**Application cache:**

`~/.cache/localfin/`

Contains temporary application data.

### Ubuntu integration

Future releases should provide:

- Desktop launcher.
- Custom application icon.
- Application menu integration.
- Native desktop notifications.
- Optional startup behavior.
- Keyboard shortcuts.
- Light and dark themes.
- Linux installation instructions.

---

## 12. Testing Strategy

Reliability is particularly important for financial software.

LocalFin should use automated testing throughout development.

### Unit tests

Test:

- Currency conversions.
- Monetary arithmetic.
- Savings calculations.
- Debt calculations.
- Net-worth calculations.
- Budget calculations.
- Daily spending allowance.
- Country-specific benchmarks.

### Integration tests

Test:

- Database initialization.
- Database migrations.
- Account creation.
- Transaction creation.
- Transaction transfers.
- Debt repayment.
- Monthly financial reports.
- Backup and restoration.

### UI tests

Test:

- Window initialization.
- Navigation.
- Transaction forms.
- Input validation.
- Dashboard rendering.
- Settings persistence.

All financial calculations should be tested against known expected results.

---

## 13. Development Roadmap

### Phase 1 — Foundation

- [x] Initialize Python project.
- [x] Configure uv and dependencies.
- [x] Establish project structure.
- [x] Implement XDG path management.
- [x] Implement SQLite connection management.
- [x] Create initial database schema.
- [x] Implement initial migration.
- [x] Create initial database tests.

### Phase 2 — Financial Data Architecture

- [ ] Implement Money and currency models.
- [ ] Implement Account model.
- [ ] Implement Category model.
- [ ] Implement Transaction model.
- [ ] Build database repositories.
- [ ] Implement CRUD operations.
- [ ] Support transfers.
- [ ] Add comprehensive database tests.

### Phase 3 — Financial Management

- [ ] Income management.
- [ ] One-time payments.
- [ ] Expense management.
- [ ] Commitment management.
- [ ] Subscription tracking.
- [ ] Debt and repayment management.
- [ ] Multi-account support.

### Phase 4 — Financial Intelligence

- [ ] Cash-flow analyzer.
- [ ] Savings rate calculator.
- [ ] Debt-to-income analyzer.
- [ ] Emergency fund planner.
- [ ] Net-worth tracking.
- [ ] Monthly financial reports.
- [ ] Spending pattern analysis.

### Phase 5 — Desktop Application

- [ ] Main application window.
- [ ] Navigation sidebar.
- [ ] Overview dashboard.
- [ ] Transaction management interface.
- [ ] Income and commitments pages.
- [ ] Debt management interface.
- [ ] Financial charts.
- [ ] Settings and preferences.

### Phase 6 — Planning and Advisor

- [ ] Country profile system.
- [ ] Currency-aware formatting.
- [ ] Country benchmark engine.
- [ ] Budget planner.
- [ ] Daily safe-to-spend calculator.
- [ ] Savings goal planner.
- [ ] Investment planning.
- [ ] Financial health reports.

### Phase 7 — Data and Security

- [ ] CSV import/export.
- [ ] Database backup and restoration.
- [ ] Optional application lock.
- [ ] Encrypted backup support.
- [ ] Data validation and recovery.
- [ ] Privacy and security review.

### Phase 8 — Open Source Release

- [ ] Documentation.
- [ ] Contribution guidelines.
- [ ] Ubuntu desktop integration.
- [ ] Packaging and installation.
- [ ] Automated release workflow.
- [ ] GitHub release.

---

## 14. Future Enhancements

Potential future capabilities:

- Local AI-powered financial assistant.
- Natural-language financial queries.
- Intelligent transaction categorization.
- Receipt scanning using OCR.
- Financial anomaly detection.
- Spending forecasts.
- What-if financial simulations.
- Multi-currency asset tracking.
- Financial independence and retirement projections.
- Optional encrypted synchronization between personal devices.

These are future enhancements, not prerequisites for the initial release.

---

## 15. Open Source and Contribution

LocalFin is intended to be an open-source project.

Contributions should be welcome for:

- New country profiles.
- Financial calculation improvements.
- UI components.
- Database optimizations.
- Documentation.
- Testing.
- Linux desktop integration.

Country profiles should be independently reviewable and include references for their financial rules and assumptions.

---

## 16. Project Philosophy

LocalFin is not intended to be another application that simply displays expenses in colorful charts.

Its purpose is to help individuals understand their financial position and make better financial decisions.

It should help users move from:

**Recording money → Understanding money → Planning money → Growing financial stability.**

The application should remain simple to use while maintaining a strong financial and technical foundation.

**LocalFin — Your finances. Your data. Your decisions.**

---

## License

To be determined. MIT is a potential choice for a permissive open-source release.