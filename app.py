from contextlib import contextmanager
from datetime import date
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from pathlib import Path
import sqlite3
from typing import Iterator

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

BASE_DIR = Path(__file__).resolve().parent
DB_PATH = str(BASE_DIR / "expense_tracker.db")
DEFAULT_CATEGORIES = ["EMI", "Rent", "Groceries", "Investment", "Utilities", "Dining"]
PAYMENT_MODES = ["UPI", "Credit Card", "Debit Card", "Bank Transfer", "Cash"]
INCOME_SOURCES = [
    "Primary Salary / Paycheck",
    "Bonus / Incentive",
    "Freelance / Side Income",
    "Dividends / Interest",
    "Other",
]


# ---------------------------------------------------------------------------
# Precision & Month Helpers
# ---------------------------------------------------------------------------
def to_decimal(value: object, default: str = "0.00") -> Decimal:
    """Safely converts numbers or strings to a 2-decimal-place Decimal."""
    fallback = Decimal(default).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return fallback
    try:
        raw = str(value).strip().replace(",", "")
        if not raw:
            return fallback
        return Decimal(raw).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    except (InvalidOperation, ValueError):
        return fallback


def shift_month(month_str: str, delta_months: int) -> str:
    """Shifts a 'YYYY-MM' string forward or backward by delta_months."""
    year, month = map(int, month_str.split("-"))
    total_months = (year * 12 + (month - 1)) + delta_months
    new_year, rem = divmod(total_months, 12)
    new_month = rem + 1
    return f"{new_year:04d}-{new_month:02d}"


def build_month_options(
    recorded_months: list[str],
    active_month: str,
    current_month: str,
    past_window: int = 12,
    future_window: int = 3,
) -> list[str]:
    """Builds a sorted descending list of 'YYYY-MM' options covering history, active, and near-term months."""
    months = set(m for m in recorded_months if isinstance(m, str) and len(m) == 7 and "-" in m)
    months.add(current_month)
    months.add(active_month)
    for offset in range(-past_window, future_window + 1):
        months.add(shift_month(current_month, offset))
    return sorted(months, reverse=True)


def set_flash(key: str, ok: bool, message: str) -> None:
    st.session_state[key] = ("ok" if ok else "err", message)


def render_flash(key: str) -> None:
    payload = st.session_state.pop(key, None)
    if not payload:
        return
    kind, message = payload
    if kind == "ok":
        st.success(message)
    else:
        st.error(message)


# ---------------------------------------------------------------------------
# Database Layer
# ---------------------------------------------------------------------------
@contextmanager
def db_connection(write: bool = False) -> Iterator[sqlite3.Connection]:
    conn = sqlite3.connect(DB_PATH, timeout=30.0, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA foreign_keys = ON;")
        if write:
            with conn:
                yield conn
            conn.commit()
        else:
            yield conn
    finally:
        conn.close()


def init_db() -> None:
    """Initializes tables and migrates legacy category budgets if needed."""
    with db_connection(write=True) as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS categories (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL COLLATE NOCASE UNIQUE,
                monthly_budget TEXT NOT NULL DEFAULT '0.00'
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS category_budgets (
                month TEXT NOT NULL,
                category_name TEXT NOT NULL COLLATE NOCASE,
                monthly_budget TEXT NOT NULL DEFAULT '0.00',
                PRIMARY KEY (month, category_name)
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS incomes (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                received_date TEXT NOT NULL,
                source TEXT NOT NULL,
                amount TEXT NOT NULL,
                notes TEXT DEFAULT ''
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS expenses (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                txn_date TEXT NOT NULL,
                category TEXT NOT NULL,
                title TEXT NOT NULL,
                amount TEXT NOT NULL,
                payment_mode TEXT NOT NULL DEFAULT 'UPI',
                notes TEXT DEFAULT ''
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS debts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                direction TEXT NOT NULL CHECK(direction IN ('Lent', 'Borrowed')),
                person TEXT NOT NULL,
                principal TEXT NOT NULL,
                settled TEXT NOT NULL DEFAULT '0.00',
                txn_date TEXT NOT NULL,
                due_date TEXT,
                status TEXT NOT NULL DEFAULT 'Open' CHECK(status IN ('Open', 'Settled')),
                notes TEXT DEFAULT ''
            )
        """)

        for cat in DEFAULT_CATEGORIES:
            conn.execute(
                "INSERT OR IGNORE INTO categories (name, monthly_budget) VALUES (?, '0.00')",
                (cat,),
            )

        # One-time migration: if category_budgets is empty, seed current month from categories.monthly_budget
        existing_budget_rows = conn.execute("SELECT COUNT(*) AS cnt FROM category_budgets").fetchone()["cnt"]
        if existing_budget_rows == 0:
            cur_month = date.today().strftime("%Y-%m")
            cat_rows = conn.execute("SELECT name, monthly_budget FROM categories").fetchall()
            for r in cat_rows:
                conn.execute(
                    """
                    INSERT OR IGNORE INTO category_budgets (month, category_name, monthly_budget)
                    VALUES (?, ?, ?)
                    """,
                    (cur_month, r["name"], f"{to_decimal(r['monthly_budget']):.2f}"),
                )


def get_all_categories() -> list[str]:
    with db_connection(write=False) as conn:
        rows = conn.execute("SELECT name FROM categories ORDER BY name ASC").fetchall()
    names = [r["name"] for r in rows if r["name"]]
    return names if names else list(DEFAULT_CATEGORIES)


def get_month_budgets_df(month_str: str) -> pd.DataFrame:
    """Returns all categories with their budget specifically set for month_str."""
    with db_connection(write=False) as conn:
        rows = conn.execute(
            """
            SELECT
                c.name AS name,
                COALESCE(cb.monthly_budget, '0.00') AS monthly_budget
            FROM categories c
            LEFT JOIN category_budgets cb
              ON LOWER(c.name) = LOWER(cb.category_name) AND cb.month = ?
            ORDER BY c.name ASC
            """,
            (month_str,),
        ).fetchall()

    if not rows:
        return pd.DataFrame(columns=["name", "monthly_budget", "budget_dec", "budget_float"])

    df = pd.DataFrame([dict(r) for r in rows])
    df["budget_dec"] = df["monthly_budget"].apply(to_decimal)
    df["budget_float"] = df["budget_dec"].astype(float)
    return df


def add_or_update_month_budget(month_str: str, category_name: str, budget_amount: Decimal) -> tuple[bool, str]:
    clean_name = " ".join((category_name or "").strip().split())
    if not clean_name:
        return False, "Category name cannot be empty."
    dec_amt = to_decimal(budget_amount)
    if dec_amt < Decimal("0.00"):
        return False, "Budget cannot be negative."

    try:
        with db_connection(write=True) as conn:
            conn.execute(
                "INSERT OR IGNORE INTO categories (name, monthly_budget) VALUES (?, '0.00')",
                (clean_name,),
            )
            canonical_row = conn.execute(
                "SELECT name FROM categories WHERE LOWER(name) = LOWER(?)",
                (clean_name,),
            ).fetchone()
            canonical_name = canonical_row["name"] if canonical_row else clean_name

            conn.execute(
                """
                INSERT INTO category_budgets (month, category_name, monthly_budget)
                VALUES (?, ?, ?)
                ON CONFLICT(month, category_name)
                DO UPDATE SET monthly_budget = excluded.monthly_budget
                """,
                (month_str, canonical_name, f"{dec_amt:.2f}"),
            )
        return True, f"Saved {month_str} budget for {canonical_name}: {dec_amt:,.2f}."
    except sqlite3.Error as exc:
        return False, f"Database error saving budget: {exc}"


def copy_budgets_from_previous_month(target_month: str) -> tuple[bool, str]:
    """Copies category budgets from the immediately preceding month into target_month."""
    prev_month = shift_month(target_month, -1)
    try:
        with db_connection(write=True) as conn:
            rows = conn.execute(
                "SELECT category_name, monthly_budget FROM category_budgets WHERE month = ?",
                (prev_month,),
            ).fetchall()
            if not rows:
                return False, f"No saved budgets found in {prev_month} to copy."

            for r in rows:
                conn.execute(
                    "INSERT OR IGNORE INTO categories (name, monthly_budget) VALUES (?, '0.00')",
                    (r["category_name"],),
                )
                conn.execute(
                    """
                    INSERT INTO category_budgets (month, category_name, monthly_budget)
                    VALUES (?, ?, ?)
                    ON CONFLICT(month, category_name)
                    DO UPDATE SET monthly_budget = excluded.monthly_budget
                    """,
                    (target_month, r["category_name"], f"{to_decimal(r['monthly_budget']):.2f}"),
                )
        return True, f"Copied {len(rows)} category budget(s) from {prev_month} into {target_month}."
    except sqlite3.Error as exc:
        return False, f"Database error copying budgets: {exc}"


def add_income(received_date: date, source: str, amount: Decimal, notes: str) -> tuple[bool, str]:
    clean_source = (source or "").strip() or INCOME_SOURCES[0]
    clean_notes = (notes or "").strip()
    dec_amt = to_decimal(amount)
    if dec_amt <= Decimal("0.00"):
        return False, "Paycheck amount must be greater than 0.00."
    try:
        with db_connection(write=True) as conn:
            conn.execute(
                """
                INSERT INTO incomes (received_date, source, amount, notes)
                VALUES (?, ?, ?, ?)
                """,
                (received_date.isoformat(), clean_source, f"{dec_amt:.2f}", clean_notes),
            )
        return True, f"Added {clean_source} ({dec_amt:,.2f}) for {received_date.strftime('%Y-%m')}."
    except sqlite3.Error as exc:
        return False, f"Database error adding paycheck: {exc}"


def delete_income(income_id: int) -> tuple[bool, str]:
    try:
        with db_connection(write=True) as conn:
            cur = conn.execute("DELETE FROM incomes WHERE id = ?", (int(income_id),))
        if cur.rowcount == 0:
            return False, f"Paycheck entry #{income_id} was already removed."
        return True, f"Deleted paycheck entry #{income_id}."
    except sqlite3.Error as exc:
        return False, f"Database error deleting paycheck: {exc}"


def delete_duplicate_incomes_for_month(month_str: str) -> tuple[bool, str]:
    """Keeps the earliest entry for identical paychecks in month_str and removes extras."""
    try:
        with db_connection(write=True) as conn:
            cur = conn.execute(
                """
                DELETE FROM incomes
                WHERE strftime('%Y-%m', received_date) = ?
                  AND id NOT IN (
                      SELECT MIN(id)
                      FROM incomes
                      WHERE strftime('%Y-%m', received_date) = ?
                      GROUP BY received_date, source, amount, notes
                  )
                """,
                (month_str, month_str),
            )
        if cur.rowcount == 0:
            return True, f"No duplicate paychecks found in {month_str}."
        return True, f"Removed {cur.rowcount} duplicate paycheck entry/entries in {month_str}."
    except sqlite3.Error as exc:
        return False, f"Database error removing duplicates: {exc}"


def get_incomes_df() -> pd.DataFrame:
    with db_connection(write=False) as conn:
        rows = conn.execute(
            "SELECT id, received_date, source, amount, notes FROM incomes ORDER BY received_date DESC, id DESC"
        ).fetchall()

    if not rows:
        return pd.DataFrame(
            columns=["id", "received_date", "month", "source", "amount", "amount_dec", "amount_float", "notes"]
        )
    df = pd.DataFrame([dict(r) for r in rows])
    df["amount_dec"] = df["amount"].apply(to_decimal)
    df["amount_float"] = df["amount_dec"].astype(float)
    df["month"] = pd.to_datetime(df["received_date"], errors="coerce").dt.strftime("%Y-%m")
    return df


def add_expense(
    txn_date: date,
    category: str,
    title: str,
    amount: Decimal,
    payment_mode: str,
    notes: str,
) -> tuple[bool, str]:
    clean_title = (title or "").strip()
    if not clean_title:
        return False, "Expense title cannot be empty."
    clean_cat = (category or "").strip()
    if not clean_cat:
        return False, "Please select or enter a valid category."
    dec_amt = to_decimal(amount)
    if dec_amt <= Decimal("0.00"):
        return False, "Expense amount must be greater than 0.00."

    try:
        with db_connection(write=True) as conn:
            conn.execute(
                "INSERT OR IGNORE INTO categories (name, monthly_budget) VALUES (?, '0.00')",
                (clean_cat,),
            )
            conn.execute(
                """
                INSERT INTO expenses (txn_date, category, title, amount, payment_mode, notes)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    txn_date.isoformat(),
                    clean_cat,
                    clean_title,
                    f"{dec_amt:.2f}",
                    payment_mode,
                    (notes or "").strip(),
                ),
            )
        return True, f"Added {clean_title} ({dec_amt:,.2f}) under {clean_cat} for {txn_date.strftime('%Y-%m')}."
    except sqlite3.Error as exc:
        return False, f"Database error adding expense: {exc}"


def delete_expense(expense_id: int) -> tuple[bool, str]:
    try:
        with db_connection(write=True) as conn:
            cur = conn.execute("DELETE FROM expenses WHERE id = ?", (int(expense_id),))
        if cur.rowcount == 0:
            return False, f"Expense #{expense_id} was already removed."
        return True, f"Deleted expense #{expense_id}."
    except sqlite3.Error as exc:
        return False, f"Database error deleting expense: {exc}"


def get_expenses_df() -> pd.DataFrame:
    with db_connection(write=False) as conn:
        rows = conn.execute(
            "SELECT id, txn_date, category, title, amount, payment_mode, notes FROM expenses ORDER BY txn_date DESC, id DESC"
        ).fetchall()

    if not rows:
        return pd.DataFrame(
            columns=["id", "txn_date", "month", "category", "title", "amount", "amount_dec", "amount_float", "payment_mode", "notes"]
        )
    df = pd.DataFrame([dict(r) for r in rows])
    df["amount_dec"] = df["amount"].apply(to_decimal)
    df["amount_float"] = df["amount_dec"].astype(float)
    df["month"] = pd.to_datetime(df["txn_date"], errors="coerce").dt.strftime("%Y-%m")
    return df


def add_debt(direction: str, person: str, principal: Decimal, txn_date: date, due_date, notes: str) -> tuple[bool, str]:
    clean_person = (person or "").strip()
    if not clean_person:
        return False, "Person or entity name cannot be empty."
    dec_p = to_decimal(principal)
    if dec_p <= Decimal("0.00"):
        return False, "Principal amount must be greater than 0.00."
    due_str = due_date.isoformat() if due_date else ""
    try:
        with db_connection(write=True) as conn:
            conn.execute(
                """
                INSERT INTO debts (direction, person, principal, settled, txn_date, due_date, status, notes)
                VALUES (?, ?, ?, '0.00', ?, ?, 'Open', ?)
                """,
                (direction, clean_person, f"{dec_p:.2f}", txn_date.isoformat(), due_str, (notes or "").strip()),
            )
        return True, f"Recorded {direction} of {dec_p:,.2f} with {clean_person}."
    except sqlite3.Error as exc:
        return False, f"Database error saving debt: {exc}"


def record_debt_repayment(debt_id: int, payment_add: Decimal) -> tuple[bool, str]:
    dec_pay = to_decimal(payment_add)
    if dec_pay <= Decimal("0.00"):
        return False, "Repayment amount must be greater than 0.00."
    try:
        with db_connection(write=True) as conn:
            row = conn.execute("SELECT principal, settled FROM debts WHERE id = ?", (int(debt_id),)).fetchone()
            if not row:
                return False, f"Debt record #{debt_id} not found."
            principal = to_decimal(row["principal"])
            new_settled = min(principal, to_decimal(row["settled"]) + dec_pay)
            new_status = "Settled" if new_settled >= principal else "Open"
            conn.execute(
                "UPDATE debts SET settled = ?, status = ? WHERE id = ?",
                (f"{new_settled:.2f}", new_status, int(debt_id)),
            )
        return True, f"Updated repayment for record #{debt_id} (Settled: {new_settled:,.2f} / {principal:,.2f})."
    except sqlite3.Error as exc:
        return False, f"Database error updating repayment: {exc}"


def delete_debt(debt_id: int) -> tuple[bool, str]:
    try:
        with db_connection(write=True) as conn:
            cur = conn.execute("DELETE FROM debts WHERE id = ?", (int(debt_id),))
        if cur.rowcount == 0:
            return False, f"Debt record #{debt_id} was already removed."
        return True, f"Deleted debt record #{debt_id}."
    except sqlite3.Error as exc:
        return False, f"Database error deleting debt: {exc}"


def get_debts_df() -> pd.DataFrame:
    with db_connection(write=False) as conn:
        rows = conn.execute(
            "SELECT id, direction, person, principal, settled, txn_date, due_date, status, notes FROM debts ORDER BY status ASC, id DESC"
        ).fetchall()

    if not rows:
        return pd.DataFrame(
            columns=["id", "direction", "person", "principal", "settled", "remaining_dec", "principal_float", "settled_float", "remaining_float", "txn_date", "due_date", "status", "notes"]
        )
    df = pd.DataFrame([dict(r) for r in rows])
    p_dec = df["principal"].apply(to_decimal)
    s_dec = df["settled"].apply(to_decimal)
    r_dec = [max(Decimal("0.00"), p - s) for p, s in zip(p_dec, s_dec)]
    df["remaining_dec"] = r_dec
    df["principal_float"] = p_dec.astype(float)
    df["settled_float"] = s_dec.astype(float)
    df["remaining_float"] = [float(x) for x in r_dec]
    return df


# ---------------------------------------------------------------------------
# Page Setup & Styling
# ---------------------------------------------------------------------------
st.set_page_config(
    page_title="Monthly Cashflow, Budget & Debt Studio",
    page_icon="💸",
    layout="wide",
    initial_sidebar_state="expanded",
)

st.markdown(
    """
<style>
    .block-container { padding-top: 1.4rem; padding-bottom: 2.2rem; }
    .kpi-card {
        background: linear-gradient(135deg, rgba(30,41,59,0.04), rgba(15,23,42,0.08));
        border: 1px solid rgba(148,163,184,0.25);
        border-radius: 14px;
        padding: 15px 17px;
    }
    .kpi-label { font-size: 0.78rem; color: #64748b; font-weight: 600; text-transform: uppercase; letter-spacing: 0.04em; }
    .kpi-value { font-size: 1.50rem; font-weight: 700; margin-top: 4px; }
    .kpi-sub { font-size: 0.77rem; color: #64748b; margin-top: 4px; }
    .positive-text { color: #16a34a; }
    .negative-text { color: #dc2626; }
</style>
""",
    unsafe_allow_html=True,
)

init_db()

current_month_str = date.today().strftime("%Y-%m")
if "selected_month" not in st.session_state:
    st.session_state["selected_month"] = current_month_str

incomes_all = get_incomes_df()
expenses_all = get_expenses_df()
debts_df = get_debts_df()

recorded_months = (
    [m for m in expenses_all["month"].dropna().tolist() if m]
    + [m for m in incomes_all["month"].dropna().tolist() if m]
)
month_options = build_month_options(
    recorded_months=recorded_months,
    active_month=st.session_state["selected_month"],
    current_month=current_month_str,
)

# ---------------------------------------------------------------------------
# Sidebar: Dynamic Month Switcher & Quick Summary
# ---------------------------------------------------------------------------
with st.sidebar:
    st.title("💸 Cashflow Studio")

    nav_prev, nav_next = st.columns(2)
    with nav_prev:
        if st.button("◀ Prev Month", use_container_width=True):
            st.session_state["selected_month"] = shift_month(st.session_state["selected_month"], -1)
            st.rerun()
    with nav_next:
        if st.button("Next Month ▶", use_container_width=True):
            st.session_state["selected_month"] = shift_month(st.session_state["selected_month"], 1)
            st.rerun()

    current_idx = month_options.index(st.session_state["selected_month"]) if st.session_state["selected_month"] in month_options else 0
    picked_month = st.selectbox("Active Month", options=month_options, index=current_idx)
    if picked_month != st.session_state["selected_month"]:
        st.session_state["selected_month"] = picked_month
        st.rerun()

    jump_date = st.date_input("Jump to Any Month/Date", value=date.today(), key="jump_month_date")
    jumped_ym = jump_date.strftime("%Y-%m")
    if st.button("Open Selected Month", use_container_width=True):
        st.session_state["selected_month"] = jumped_ym
        st.rerun()

    selected_month = st.session_state["selected_month"]
    st.caption(f"Viewing: **{selected_month}** • Local SQLite")
    st.divider()

    month_inc = incomes_all[incomes_all["month"] == selected_month] if not incomes_all.empty else incomes_all
    month_exp = expenses_all[expenses_all["month"] == selected_month] if not expenses_all.empty else expenses_all
    month_budgets_df = get_month_budgets_df(selected_month)

    total_paycheck = sum(month_inc["amount_dec"].tolist(), Decimal("0.00")) if not month_inc.empty else Decimal("0.00")
    total_budget = sum(month_budgets_df["budget_dec"].tolist(), Decimal("0.00")) if not month_budgets_df.empty else Decimal("0.00")
    total_spent = sum(month_exp["amount_dec"].tolist(), Decimal("0.00")) if not month_exp.empty else Decimal("0.00")
    net_savings = total_paycheck - total_spent
    savings_rate = (net_savings / total_paycheck * Decimal("100")) if total_paycheck > 0 else Decimal("0.00")

    st.metric("Paycheck Received", f"{total_paycheck:,.2f}")
    st.metric("Total Expenses", f"{total_spent:,.2f}")
    st.metric(
        "Remaining Savings",
        f"{net_savings:,.2f}",
        delta=f"{savings_rate:.1f}% saved" if total_paycheck > 0 else "No paycheck logged",
    )

# ---------------------------------------------------------------------------
# Header & Top KPI Row
# ---------------------------------------------------------------------------
st.title("Monthly Expense, Budget & Debt Manager")
st.caption(f"Period: **{selected_month}** — Budgets, paychecks, expenses, and analytics are stored per month.")

open_lent = (
    sum(
        debts_df[(debts_df["direction"] == "Lent") & (debts_df["status"] == "Open")]["remaining_dec"].tolist(),
        Decimal("0.00"),
    )
    if not debts_df.empty
    else Decimal("0.00")
)
open_borrowed = (
    sum(
        debts_df[(debts_df["direction"] == "Borrowed") & (debts_df["status"] == "Open")]["remaining_dec"].tolist(),
        Decimal("0.00"),
    )
    if not debts_df.empty
    else Decimal("0.00")
)

savings_cls = "positive-text" if net_savings >= 0 else "negative-text"
savings_sub = (
    f"{savings_rate:.1f}% of paycheck remaining"
    if total_paycheck > 0 and net_savings >= 0
    else ("Expenses exceed paycheck" if net_savings < 0 else "Enter paycheck to track savings")
)

k1, k2, k3, k4, k5 = st.columns(5)
with k1:
    st.markdown(
        f"""<div class="kpi-card"><div class="kpi-label">Paycheck ({selected_month})</div><div class="kpi-value">{total_paycheck:,.2f}</div><div class="kpi-sub">{len(month_inc)} credit(s)</div></div>""",
        unsafe_allow_html=True,
    )
with k2:
    st.markdown(
        f"""<div class="kpi-card"><div class="kpi-label">Expenses ({selected_month})</div><div class="kpi-value">{total_spent:,.2f}</div><div class="kpi-sub">Budget: {total_budget:,.2f}</div></div>""",
        unsafe_allow_html=True,
    )
with k3:
    st.markdown(
        f"""<div class="kpi-card"><div class="kpi-label">Remaining Savings</div><div class="kpi-value {savings_cls}">{net_savings:,.2f}</div><div class="kpi-sub">{savings_sub}</div></div>""",
        unsafe_allow_html=True,
    )
with k4:
    st.markdown(
        f"""<div class="kpi-card"><div class="kpi-label">Net Lent (Open)</div><div class="kpi-value">{open_lent:,.2f}</div><div class="kpi-sub">Owed to you</div></div>""",
        unsafe_allow_html=True,
    )
with k5:
    st.markdown(
        f"""<div class="kpi-card"><div class="kpi-label">Net Borrowed (Open)</div><div class="kpi-value">{open_borrowed:,.2f}</div><div class="kpi-sub">You owe others</div></div>""",
        unsafe_allow_html=True,
    )

st.write("")

tab_main, tab_analysis, tab_debt = st.tabs([
    "📋 Paycheck, Monthly Budgets & Expenses",
    "📊 Monthly & Historical Analysis",
    "🤝 Debt & Loans (Lent / Borrowed)",
])

# ===========================================================================
# TAB 1: PAYCHECK, MONTHLY BUDGETS & EXPENSES
# ===========================================================================
with tab_main:
    with st.container(border=True):
        st.subheader(f"💵 Monthly Paycheck & Savings ({selected_month})")
        inc_form_col, inc_list_col = st.columns([1.15, 1.35], gap="large")

        with inc_form_col:
            render_flash("income_flash_msg")
            default_day = min(date.today().day, 28)
            default_inc_date = date.fromisoformat(f"{selected_month}-{default_day:02d}") if selected_month != current_month_str else date.today()

            with st.form("paycheck_form", clear_on_submit=True):
                p1, p2 = st.columns(2)
                with p1:
                    inc_date = st.date_input("Received Date", value=default_inc_date, key="inc_date_input")
                with p2:
                    inc_source = st.selectbox("Income Source", options=INCOME_SOURCES)
                inc_amt = st.number_input("Paycheck Amount Received", min_value=0.01, step=1000.0, format="%.2f")
                inc_notes = st.text_input("Notes (Optional)", placeholder="e.g., Monthly salary credited")
                if st.form_submit_button("Add Paycheck", type="primary"):
                    ok, msg = add_income(inc_date, inc_source, to_decimal(inc_amt), inc_notes)
                    set_flash("income_flash_msg", ok, msg)
                    if ok:
                        st.session_state["selected_month"] = inc_date.strftime("%Y-%m")
                    st.rerun()

        with inc_list_col:
            m_a, m_b, m_c = st.columns(3)
            m_a.metric("Received", f"{total_paycheck:,.2f}")
            m_b.metric("Spent", f"{total_spent:,.2f}")
            m_c.metric("Savings Left", f"{net_savings:,.2f}")

            if total_paycheck > 0:
                used_ratio = min(1.0, max(0.0, float(total_spent / total_paycheck)))
                st.caption(
                    f"Spent **{used_ratio * 100:.1f}%** of paycheck • Remaining savings: **{max(Decimal('0.00'), net_savings):,.2f}**"
                )
                st.progress(used_ratio)
            else:
                st.info(f"No paycheck logged for {selected_month} yet. Add one on the left to calculate remaining savings.")

            render_flash("income_action_msg")

            if not month_inc.empty:
                hdr_l, hdr_r = st.columns([3, 1.3])
                with hdr_l:
                    st.markdown(f"**Paychecks in {selected_month}**")
                with hdr_r:
                    if st.button("Remove Duplicates", key=f"dedup_inc_{selected_month}"):
                        ok, msg = delete_duplicate_incomes_for_month(selected_month)
                        set_flash("income_action_msg", ok, msg)
                        st.rerun()

                for _, r in month_inc.iterrows():
                    inc_id = int(r["id"])
                    note_txt = f" • {r['notes']}" if r["notes"] else ""
                    with st.container(border=True):
                        c_info, c_del = st.columns([4.2, 1.1], vertical_alignment="center")
                        with c_info:
                            st.markdown(f"**{r['source']}** — `{to_decimal(r['amount']):,.2f}`")
                            st.caption(f"Date: {r['received_date']}{note_txt}")
                        with c_del:
                            if st.button("Delete", key=f"del_inc_{inc_id}", use_container_width=True):
                                ok, msg = delete_income(inc_id)
                                set_flash("income_action_msg", ok, msg)
                                st.rerun()

    st.write("")
    left_col, right_col = st.columns([1.05, 1.25], gap="large")

    with left_col:
        st.subheader(f"1. Set {selected_month} Budget & Add Categories")
        render_flash("budget_flash_msg")

        prev_m = shift_month(selected_month, -1)
        if st.button(f"Copy Budgets from {prev_m} → {selected_month}", use_container_width=True):
            ok, msg = copy_budgets_from_previous_month(selected_month)
            set_flash("budget_flash_msg", ok, msg)
            st.rerun()

        all_cats = get_all_categories()
        with st.form("month_budget_form", clear_on_submit=True):
            mode = st.radio("Category Mode", ["Existing Category", "New Category"], horizontal=True)
            if mode == "Existing Category":
                cat_input = st.selectbox("Category", options=all_cats)
            else:
                cat_input = st.text_input("New Category Name", placeholder="e.g., Travel, Medical, Fitness")

            budget_input = st.number_input(
                f"Budget for {selected_month}",
                min_value=0.0,
                step=500.0,
                format="%.2f",
            )
            if st.form_submit_button("Save Monthly Budget", type="primary"):
                ok, msg = add_or_update_month_budget(selected_month, cat_input, to_decimal(budget_input))
                set_flash("budget_flash_msg", ok, msg)
                st.rerun()

        st.divider()
        st.subheader("2. Log Expense")
        render_flash("expense_flash_msg")
        default_exp_date = date.fromisoformat(f"{selected_month}-{default_day:02d}") if selected_month != current_month_str else date.today()

        with st.form("expense_form", clear_on_submit=True):
            exp_date = st.date_input("Transaction Date", value=default_exp_date, key="exp_date_input")
            exp_cat = st.selectbox("Category", options=get_all_categories(), key="exp_cat_select")
            exp_title = st.text_input("Title / Merchant", placeholder="e.g., House Rent, Grocery Store, EMI")
            ea, eb = st.columns(2)
            with ea:
                exp_amt = st.number_input("Amount", min_value=0.01, step=50.0, format="%.2f")
            with eb:
                exp_mode = st.selectbox("Payment Mode", options=PAYMENT_MODES)
            exp_notes = st.text_input("Notes (Optional)", placeholder="Details or remarks")
            if st.form_submit_button("Add Expense", type="primary"):
                ok, msg = add_expense(exp_date, exp_cat, exp_title, to_decimal(exp_amt), exp_mode, exp_notes)
                set_flash("expense_flash_msg", ok, msg)
                if ok:
                    st.session_state["selected_month"] = exp_date.strftime("%Y-%m")
                st.rerun()

    with right_col:
        st.subheader(f"Category Budget vs. Actual ({selected_month})")

        spent_map: dict[str, Decimal] = {}
        if not month_exp.empty:
            for _, r in month_exp.iterrows():
                k = r["category"]
                spent_map[k] = spent_map.get(k, Decimal("0.00")) + r["amount_dec"]

        budget_map: dict[str, Decimal] = {}
        if not month_budgets_df.empty:
            for _, r in month_budgets_df.iterrows():
                budget_map[r["name"]] = r["budget_dec"]

        display_categories = list(budget_map.keys())
        for k in spent_map:
            if not any(existing.lower() == k.lower() for existing in display_categories):
                display_categories.append(k)

        if not display_categories:
            st.info("No categories available yet.")
        else:
            for cat_name in display_categories:
                b_val = budget_map.get(cat_name, Decimal("0.00"))
                s_val = sum(
                    amt for c, amt in spent_map.items() if c.lower() == cat_name.lower()
                )
                if not isinstance(s_val, Decimal):
                    s_val = to_decimal(s_val)

                diff = b_val - s_val
                if b_val > Decimal("0.00"):
                    pct = float(s_val / b_val)
                    bar_val = min(1.0, max(0.0, pct))
                    if s_val > b_val:
                        line = f"**{cat_name}** — Spent `{s_val:,.2f}` / `{b_val:,.2f}` 🔴 *Over by {abs(diff):,.2f}*"
                    else:
                        line = f"**{cat_name}** — Spent `{s_val:,.2f}` / `{b_val:,.2f}` 🟢 *{diff:,.2f} left*"
                else:
                    bar_val = 1.0 if s_val > Decimal("0.00") else 0.0
                    line = f"**{cat_name}** — Spent `{s_val:,.2f}` *(Budget: 0.00)*"

                st.markdown(line)
                st.progress(bar_val)


# ===========================================================================
# TAB 2: MONTHLY & HISTORICAL ANALYSIS
# ===========================================================================
with tab_analysis:
    st.subheader(f"Detailed Expense Analysis — {selected_month}")
    render_flash("ledger_flash_msg")

    if month_exp.empty:
        st.info(f"No expenses logged in {selected_month}.")
    else:
        f1, f2, f3 = st.columns(3)
        with f1:
            cat_opts = sorted(month_exp["category"].unique().tolist())
            sel_cats = st.multiselect("Categories", options=cat_opts, default=cat_opts, key=f"f_cats_{selected_month}")
        with f2:
            mode_opts = sorted(month_exp["payment_mode"].unique().tolist())
            sel_modes = st.multiselect("Payment Modes", options=mode_opts, default=mode_opts, key=f"f_modes_{selected_month}")
        with f3:
            query_txt = st.text_input("Search Title or Notes", placeholder="Filter rows...", key=f"f_search_{selected_month}")

        filtered_exp = month_exp[
            month_exp["category"].isin(sel_cats) & month_exp["payment_mode"].isin(sel_modes)
        ].copy()
        if query_txt.strip():
            needle = query_txt.strip().lower()
            filtered_exp = filtered_exp[
                filtered_exp["title"].str.lower().str.contains(needle, na=False)
                | filtered_exp["notes"].str.lower().str.contains(needle, na=False)
            ]

        filt_total = sum(filtered_exp["amount_dec"].tolist(), Decimal("0.00")) if not filtered_exp.empty else Decimal("0.00")
        filt_avg = (filt_total / Decimal(len(filtered_exp))) if len(filtered_exp) > 0 else Decimal("0.00")
        top_category = (
            filtered_exp.groupby("category")["amount_float"].sum().idxmax()
            if not filtered_exp.empty
            else "—"
        )

        a1, a2, a3 = st.columns(3)
        a1.metric("Filtered Spend", f"{filt_total:,.2f}")
        a2.metric("Average Expense", f"{filt_avg:,.2f}")
        a3.metric("Highest Category", top_category)

        if not filtered_exp.empty:
            ch_left, ch_right = st.columns(2)
            with ch_left:
                pie_df = (
                    filtered_exp.groupby("category", as_index=False)["amount_float"]
                    .sum()
                    .sort_values("amount_float", ascending=False)
                )
                fig_pie = px.pie(
                    pie_df,
                    values="amount_float",
                    names="category",
                    hole=0.45,
                    title=f"Spending Share ({selected_month})",
                )
                fig_pie.update_layout(margin=dict(t=40, b=10, l=10, r=10))
                st.plotly_chart(fig_pie, use_container_width=True)

            with ch_right:
                bar_rows = []
                for _, br in month_budgets_df.iterrows():
                    cname = br["name"]
                    b_f = float(br["budget_dec"])
                    s_f = float(filtered_exp[filtered_exp["category"].str.lower() == cname.lower()]["amount_float"].sum())
                    bar_rows.append({"Category": cname, "Budget": b_f, "Actual": s_f})
                bar_df = pd.DataFrame(bar_rows)
                if not bar_df.empty:
                    fig_bva = go.Figure(
                        data=[
                            go.Bar(name="Budget", x=bar_df["Category"], y=bar_df["Budget"]),
                            go.Bar(name="Actual", x=bar_df["Category"], y=bar_df["Actual"]),
                        ]
                    )
                    fig_bva.update_layout(
                        barmode="group",
                        title=f"Budget vs. Actual ({selected_month})",
                        margin=dict(t=40, b=10, l=10, r=10),
                    )
                    st.plotly_chart(fig_bva, use_container_width=True)

            ledger_cols = ["id", "txn_date", "category", "title", "amount", "payment_mode", "notes"]
            st.markdown("#### Expense Transactions")
            st.dataframe(filtered_exp[ledger_cols], use_container_width=True, hide_index=True)

            st.download_button(
                "⬇️ Download CSV for Selected Filters",
                data=filtered_exp[ledger_cols].to_csv(index=False).encode("utf-8"),
                file_name=f"expenses_{selected_month}.csv",
                mime="text/csv",
            )

            with st.expander("Delete an Expense Entry"):
                for _, er in filtered_exp.iterrows():
                    eid = int(er["id"])
                    ec1, ec2 = st.columns([4.5, 1], vertical_alignment="center")
                    with ec1:
                        st.write(f"**#{eid}** • {er['txn_date']} • **{er['category']}** — {er['title']} (`{er['amount']}`)")
                    with ec2:
                        if st.button("Delete", key=f"del_exp_row_{eid}"):
                            ok, msg = delete_expense(eid)
                            set_flash("ledger_flash_msg", ok, msg)
                            st.rerun()
        else:
            st.warning("No expenses match the active filters.")

    # Multi-Month Historical Trend Across All Recorded Months
    st.divider()
    st.subheader("📈 Multi-Month Cashflow & Savings History")
    all_data_months = sorted(set(recorded_months))
    if not all_data_months:
        st.info("Add paychecks or expenses across months to view historical trends.")
    else:
        history_records = []
        for m_str in all_data_months:
            m_inc_dec = (
                sum(incomes_all[incomes_all["month"] == m_str]["amount_dec"].tolist(), Decimal("0.00"))
                if not incomes_all.empty
                else Decimal("0.00")
            )
            m_exp_dec = (
                sum(expenses_all[expenses_all["month"] == m_str]["amount_dec"].tolist(), Decimal("0.00"))
                if not expenses_all.empty
                else Decimal("0.00")
            )
            m_bud_df = get_month_budgets_df(m_str)
            m_bud_dec = sum(m_bud_df["budget_dec"].tolist(), Decimal("0.00")) if not m_bud_df.empty else Decimal("0.00")
            m_sav_dec = m_inc_dec - m_exp_dec
            history_records.append(
                {
                    "Month": m_str,
                    "Paycheck": float(m_inc_dec),
                    "Budget": float(m_bud_dec),
                    "Expenses": float(m_exp_dec),
                    "Savings": float(m_sav_dec),
                }
            )

        hist_df = pd.DataFrame(history_records)
        fig_hist = go.Figure(
            data=[
                go.Bar(name="Paycheck", x=hist_df["Month"], y=hist_df["Paycheck"]),
                go.Bar(name="Budget", x=hist_df["Month"], y=hist_df["Budget"]),
                go.Bar(name="Expenses", x=hist_df["Month"], y=hist_df["Expenses"]),
                go.Bar(name="Savings", x=hist_df["Month"], y=hist_df["Savings"]),
            ]
        )
        fig_hist.update_layout(
            barmode="group",
            title="Month-over-Month Paycheck, Budget, Expenses & Savings",
            margin=dict(t=40, b=10, l=10, r=10),
            height=360,
        )
        st.plotly_chart(fig_hist, use_container_width=True)
        st.dataframe(hist_df, use_container_width=True, hide_index=True)


# ===========================================================================
# TAB 3: DEBT & LOANS (LENT / BORROWED)
# ===========================================================================
with tab_debt:
    render_flash("debt_flash_msg")
    d_left, d_right = st.columns([1.05, 1.45], gap="large")

    with d_left:
        st.subheader("Record Lent or Borrowed Money")
        with st.form("debt_form", clear_on_submit=True):
            direction = st.radio(
                "Type",
                options=["Lent", "Borrowed"],
                captions=["Someone owes you", "You owe someone"],
                horizontal=True,
            )
            person = st.text_input("Person / Entity Name", placeholder="e.g., Aarav, Priya, Loan")
            principal = st.number_input("Principal Amount", min_value=0.01, step=100.0, format="%.2f")
            dd1, dd2 = st.columns(2)
            with dd1:
                d_start = st.date_input("Date", value=date.today(), key="debt_start")
            with dd2:
                d_due = st.date_input("Due Date (Optional)", value=None, key="debt_due")
            d_notes = st.text_input("Notes (Optional)", placeholder="e.g., Shared bill, emergency")
            if st.form_submit_button("Save Debt Record", type="primary"):
                ok, msg = add_debt(direction, person, to_decimal(principal), d_start, d_due, d_notes)
                set_flash("debt_flash_msg", ok, msg)
                st.rerun()

        if not debts_df.empty:
            open_debts = debts_df[debts_df["status"] == "Open"]
            if not open_debts.empty:
                st.divider()
                st.subheader("Record Repayment")
                with st.form("repay_form", clear_on_submit=True):
                    label_to_id = {
                        f"#{r['id']} • {r['direction']} — {r['person']} (Left: {r['remaining_dec']:,.2f})": int(r["id"])
                        for _, r in open_debts.iterrows()
                    }
                    chosen = st.selectbox("Open Record", options=list(label_to_id.keys()))
                    repay_val = st.number_input("Repayment Amount", min_value=0.01, step=100.0, format="%.2f")
                    if st.form_submit_button("Apply Repayment"):
                        ok, msg = record_debt_repayment(label_to_id[chosen], to_decimal(repay_val))
                        set_flash("debt_flash_msg", ok, msg)
                        st.rerun()

    with d_right:
        st.subheader("Debt Ledger")
        if debts_df.empty:
            st.info("No lent or borrowed records yet.")
        else:
            st_filter = st.multiselect("Status", options=["Open", "Settled"], default=["Open", "Settled"])
            dir_filter = st.multiselect("Direction", options=["Lent", "Borrowed"], default=["Lent", "Borrowed"])

            visible_debts = debts_df[
                debts_df["status"].isin(st_filter) & debts_df["direction"].isin(dir_filter)
            ]

            for _, r in visible_debts.iterrows():
                rid = int(r["id"])
                p_val = to_decimal(r["principal"])
                s_val = to_decimal(r["settled"])
                rem_val = r["remaining_dec"]
                progress_ratio = float(s_val / p_val) if p_val > Decimal("0.00") else 1.0

                with st.container(border=True):
                    top_l, top_r = st.columns([3, 1.2])
                    with top_l:
                        st.markdown(f"**#{rid} • {r['person']}** — `{r['direction']}` ({r['status']})")
                        due_part = f" • Due: {r['due_date']}" if r["due_date"] else ""
                        note_part = f" • {r['notes']}" if r["notes"] else ""
                        st.caption(f"Date: {r['txn_date']}{due_part}{note_part}")
                    with top_r:
                        st.markdown(f"**Remaining:** `{rem_val:,.2f}`")
                        st.caption(f"Settled: {s_val:,.2f} / {p_val:,.2f}")
                    st.progress(min(1.0, max(0.0, progress_ratio)))
                    if st.button("Delete Record", key=f"del_debt_{rid}"):
                        ok, msg = delete_debt(rid)
                        set_flash("debt_flash_msg", ok, msg)
                        st.rerun()