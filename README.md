# Cashflow & Expense Studio

A local-first personal finance application built with **Python**, **Streamlit**, **SQLite**, **Pandas**, and **Plotly** to manage monthly paychecks, per-month category budgets, expenses, remaining savings, and lent/borrowed debts.

## Features

* **Paycheck & Remaining Savings Tracking:** Log one or more monthly income entries (salary, bonus, freelance, dividends, etc.) and automatically compute **Remaining Savings (`Paycheck − Expenses`)** and **Savings Rate (%)**.
* **Per-Month Category Budgets:** Set independent budgets per `YYYY-MM` period across default (`EMI`, `Rent`, `Groceries`, `Investment`, `Utilities`, `Dining`) or custom categories, with a one-click **Copy Budgets from Previous Month** action.
* **Dynamic Month Navigation:** Switch across past, current, and upcoming months using **Prev/Next** controls, the month selector, or a date picker while keeping every month's records intact in SQLite.
* **Expense Ledger & Analytics:** Filter transactions by category, payment mode, or keyword, inspect category spend share and budget-vs.-actual charts, export filtered CSVs, and view multi-month cashflow trends.
* **Debt & Loan Management:** Track money **Lent** (owed to you) and **Borrowed** (owed by you), record partial or full repayments, and filter open vs. settled balances.
* **Exact Monetary Precision:** Uses Python's `Decimal` (`ROUND_HALF_UP`) for currency calculations and stores data locally in SQLite (`expense_tracker.db`).

## Tech Stack

* **UI:** Streamlit
* **Database:** SQLite3
* **Data & Charts:** Pandas, Plotly (`plotly.express`, `plotly.graph_objects`)
* **Precision Arithmetic:** Python `decimal.Decimal`

## Project Structure

```text
.
├── app.py               # Main Streamlit application, database layer, and UI tabs
├── expense_tracker.db   # Auto-generated local SQLite database (created on first run)
└── README.md            # Project documentation
```

## Quick Start

1. **Install dependencies:**

   ```bash
   pip install streamlit pandas plotly
   ```

2. **Run the application:**

   ```bash
   streamlit run app.py
   ```

3. **Open in browser:** Streamlit launches a local server (typically `http://localhost:8501`).

## Notes on Data & Privacy

* All records stay locally on your machine inside `expense_tracker.db` next to `app.py`.
* Back up `expense_tracker.db` periodically if you want an extra copy of your financial history.
