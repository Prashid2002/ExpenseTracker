"""Monthly Expense Tracker - Streamlit + SQLite + Plotly.
Run:  streamlit run app.py
"""
import calendar
import sqlite3
from datetime import date

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

DB = "expenses.db"
CUR = "₹"
DEFAULT_CATS = {"Rent": 15000, "EMI": 12000, "Groceries": 8000, "Investment": 10000,
                "Utilities": 3000, "Transport": 2500, "Dining Out": 3000,
                "Health": 2000, "Entertainment": 2000, "Shopping": 3000}
MODES = ["UPI", "Credit Card", "Debit Card", "Cash", "Net Banking"]
INK, TEAL, SAFFRON, CORAL = "#12332F", "#1F7A6D", "#E9A23B", "#D1495B"
PALETTE = [TEAL, SAFFRON, "#3D5A80", CORAL, "#8FB8A8", "#7B6D8D", "#C9B037", "#5E8C61", "#B5651D", "#4F6D7A"]

st.set_page_config(page_title="Expense Tracker", page_icon="💰", layout="wide")

st.markdown(f"""
<style>
@import url('https://fonts.googleapis.com/css2?family=DM+Sans:wght@400;500;700&display=swap');
html, body, [class*="css"] {{ font-family: 'DM Sans', sans-serif; }}
.block-container {{ padding-top: 2rem; max-width: 1250px; }}
.kpi {{ background:#fff; border:1px solid #E3E8E5; border-left:5px solid var(--c); border-radius:10px;
        padding:14px 18px; box-shadow:0 1px 3px rgba(18,51,47,.06); }}
.kpi .l {{ color:#5F6F6B; font-size:.85rem; }}
.kpi .v {{ color:{INK}; font-size:1.65rem; font-weight:700; line-height:1.3; }}
.kpi .s {{ color:#8A9894; font-size:.78rem; }}
.stTabs [data-baseweb="tab-list"] {{ gap:6px; border-bottom:1px solid #E3E8E5; }}
.stTabs [data-baseweb="tab"] {{ padding:8px 18px; font-weight:500; }}
.stTabs [aria-selected="true"] {{ color:{TEAL}; }}
h1, h2, h3 {{ color:{INK}; }}
</style>
""", unsafe_allow_html=True)


# ---------- database ----------
def conn():
    c = sqlite3.connect(DB)
    c.row_factory = sqlite3.Row
    return c


def run(sql, params=()):
    with conn() as c:
        c.execute(sql, params)


def runmany(sql, rows):
    with conn() as c:
        c.executemany(sql, rows)


def read(sql, params=()):
    with conn() as c:
        return pd.read_sql_query(sql, c, params=params)


def init_db():
    with conn() as c:
        c.executescript("""
        CREATE TABLE IF NOT EXISTS categories(name TEXT PRIMARY KEY);
        CREATE TABLE IF NOT EXISTS budgets(month TEXT, category TEXT, amount REAL, PRIMARY KEY(month, category));
        CREATE TABLE IF NOT EXISTS expenses(id INTEGER PRIMARY KEY AUTOINCREMENT, date TEXT, category TEXT,
            description TEXT, amount REAL, mode TEXT);
        CREATE TABLE IF NOT EXISTS debts(id INTEGER PRIMARY KEY AUTOINCREMENT, person TEXT, kind TEXT,
            amount REAL, date TEXT, due_date TEXT, note TEXT);
        CREATE TABLE IF NOT EXISTS debt_payments(id INTEGER PRIMARY KEY AUTOINCREMENT, debt_id INTEGER,
            date TEXT, amount REAL);
        """)
        if c.execute("SELECT COUNT(*) FROM categories").fetchone()[0] == 0:
            c.executemany("INSERT INTO categories VALUES(?)", [(k,) for k in DEFAULT_CATS])


init_db()


def money(x):
    return f"{CUR}{x:,.0f}"


def kpi(label, value, sub="", color=TEAL):
    st.markdown(f'<div class="kpi" style="--c:{color}"><div class="l">{label}</div>'
                f'<div class="v">{value}</div><div class="s">{sub}&nbsp;</div></div>', unsafe_allow_html=True)


def style_fig(fig, h=340):
    fig.update_layout(height=h, margin=dict(l=10, r=10, t=40, b=10), font_family="DM Sans",
                      paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
                      legend=dict(orientation="h", y=-0.15))
    return fig


# ---------- sidebar: month picker ----------
today = date.today()
with st.sidebar:
    st.title("💰 Expense Tracker")
    year = st.selectbox("Year", range(today.year - 3, today.year + 2), index=3)
    month = st.selectbox("Month", range(1, 13), index=today.month - 1, format_func=lambda m: calendar.month_name[m])
    MONTH = f"{year}-{month:02d}"
    DAYS = calendar.monthrange(year, month)[1]
    st.caption(f"Viewing **{calendar.month_name[month]} {year}**")

cats = read("SELECT name FROM categories ORDER BY name")["name"].tolist()
budget_df = read("SELECT category, amount FROM budgets WHERE month=?", (MONTH,))
budgets = dict(zip(budget_df.category, budget_df.amount))
exp = read("SELECT * FROM expenses WHERE date LIKE ? ORDER BY date DESC, id DESC", (MONTH + "%",))
exp["date"] = pd.to_datetime(exp["date"])
total_budget = sum(budgets.get(c, 0) for c in cats)
spent = exp.amount.sum()
by_cat = exp.groupby("category").amount.sum()

st.title("Monthly Expense Tracker")
tabs = st.tabs(["📊 Dashboard", "🎯 Budget", "🧾 Expenses", "🤝 Debts & Loans", "🔍 Analysis"])

# ---------- Dashboard ----------
with tabs[0]:
    remaining = total_budget - spent
    is_current = (year, month) == (today.year, today.month)
    elapsed = today.day if is_current else DAYS
    projected = spent / max(elapsed, 1) * DAYS if is_current else spent
    c1, c2, c3, c4 = st.columns(4)
    with c1: kpi("Total budget", money(total_budget), f"{len(cats)} categories")
    with c2: kpi("Spent", money(spent), f"{spent / total_budget:.0%} of budget" if total_budget else "No budget set", SAFFRON)
    with c3: kpi("Remaining", money(remaining), "Over budget" if remaining < 0 else "Still available",
                 CORAL if remaining < 0 else TEAL)
    with c4: kpi("Projected month-end", money(projected), f"{money(spent / max(elapsed, 1))} per day", "#3D5A80")
    st.write("")

    if total_budget and projected > total_budget and is_current:
        st.warning(f"At the current pace you will spend {money(projected)}, which is {money(projected - total_budget)} over budget.")

    left, right = st.columns([3, 2])
    with left:
        st.subheader("Budget vs actual")
        rows = [(c, budgets.get(c, 0), by_cat.get(c, 0)) for c in cats]
        bd = pd.DataFrame(rows, columns=["Category", "Budget", "Spent"])
        fig = go.Figure()
        fig.add_bar(name="Budget", x=bd.Category, y=bd.Budget, marker_color="#C9D8D3")
        fig.add_bar(name="Spent", x=bd.Category, y=bd.Spent,
                    marker_color=[CORAL if s > b > 0 else TEAL for b, s in zip(bd.Budget, bd.Spent)])
        fig.update_layout(barmode="group")
        st.plotly_chart(style_fig(fig, 360), use_container_width=True)
    with right:
        st.subheader("Where the money went")
        if spent:
            fig = px.pie(by_cat.reset_index(), names="category", values="amount", hole=0.55,
                         color_discrete_sequence=PALETTE)
            st.plotly_chart(style_fig(fig, 360), use_container_width=True)
        else:
            st.info("No expenses yet. Add one in the Expenses tab.")

    st.subheader("Category progress")
    cols = st.columns(2)
    for i, (c, b, s) in enumerate(rows):
        with cols[i % 2]:
            pct = s / b if b else 0
            st.markdown(f"**{c}** &nbsp; {money(s)} / {money(b)}" + (" &nbsp; 🔴 over" if b and s > b else
                                                                    " &nbsp; 🟠 near limit" if b and pct > 0.8 else ""))
            st.progress(min(pct, 1.0))

# ---------- Budget ----------
with tabs[1]:
    st.subheader(f"Budget for {calendar.month_name[month]} {year}")
    ed = pd.DataFrame({"Category": cats, "Budget": [float(budgets.get(c, 0)) for c in cats]})
    edited = st.data_editor(ed, hide_index=True, use_container_width=True, disabled=["Category"],
                            column_config={"Budget": st.column_config.NumberColumn(f"Budget ({CUR})", min_value=0, step=500)})
    b1, b2, _ = st.columns([1, 1.4, 3])
    if b1.button("Save budget", type="primary"):
        runmany("INSERT OR REPLACE INTO budgets VALUES(?,?,?)", [(MONTH, r.Category, r.Budget) for r in edited.itertuples()])
        st.toast("Budget saved")
        st.rerun()
    if b2.button("Copy from previous month"):
        py, pm = (year - 1, 12) if month == 1 else (year, month - 1)
        prev = read("SELECT category, amount FROM budgets WHERE month=?", (f"{py}-{pm:02d}",))
        if prev.empty:
            st.error("The previous month has no budget to copy.")
        else:
            runmany("INSERT OR REPLACE INTO budgets VALUES(?,?,?)", [(MONTH, r.category, r.amount) for r in prev.itertuples()])
            st.rerun()
    st.caption(f"Total planned: **{money(edited.Budget.sum())}**")

    st.divider()
    st.subheader("Manage categories")
    a, b = st.columns(2)
    with a:
        with st.form("add_cat", clear_on_submit=True):
            new = st.text_input("New category", placeholder="e.g. Insurance, Gym, Subscriptions")
            amt = st.number_input(f"Budget this month ({CUR})", min_value=0, step=500)
            if st.form_submit_button("Add category"):
                new = new.strip().title()
                if not new:
                    st.error("Enter a category name.")
                elif new in cats:
                    st.error(f"{new} already exists.")
                else:
                    run("INSERT INTO categories VALUES(?)", (new,))
                    run("INSERT OR REPLACE INTO budgets VALUES(?,?,?)", (MONTH, new, amt))
                    st.rerun()
    with b:
        with st.form("del_cat"):
            victim = st.selectbox("Remove category", cats)
            st.caption("Existing expenses in this category are kept but will not count toward a budget.")
            if st.form_submit_button("Remove category"):
                run("DELETE FROM categories WHERE name=?", (victim,))
                run("DELETE FROM budgets WHERE category=?", (victim,))
                st.rerun()

# ---------- Expenses ----------
with tabs[2]:
    st.subheader("Add an expense")
    with st.form("add_exp", clear_on_submit=True):
        f1, f2, f3, f4 = st.columns(4)
        d = f1.date_input("Date", value=today if is_current else date(year, month, 1))
        cat = f2.selectbox("Category", cats)
        amount = f3.number_input(f"Amount ({CUR})", min_value=0.0, step=100.0)
        mode = f4.selectbox("Paid via", MODES)
        desc = st.text_input("Description", placeholder="What was it for?")
        if st.form_submit_button("Add expense", type="primary"):
            if amount <= 0:
                st.error("Enter an amount greater than zero.")
            else:
                run("INSERT INTO expenses(date,category,description,amount,mode) VALUES(?,?,?,?,?)",
                    (d.isoformat(), cat, desc, amount, mode))
                st.rerun()

    st.subheader("Transactions")
    s1, s2 = st.columns([2, 1])
    pick = s1.multiselect("Filter by category", cats)
    q = s2.text_input("Search description")
    view = exp.copy()
    if pick: view = view[view.category.isin(pick)]
    if q: view = view[view.description.fillna("").str.contains(q, case=False)]
    if view.empty:
        st.info("No transactions match. Add an expense above or change the filters.")
    else:
        view = view.assign(date=view.date.dt.date, Delete=False)
        out = st.data_editor(view[["id", "date", "category", "description", "amount", "mode", "Delete"]],
                             hide_index=True, use_container_width=True,
                             disabled=["id", "date", "category", "description", "amount", "mode"],
                             column_config={"id": None, "amount": st.column_config.NumberColumn(f"Amount ({CUR})", format="%.0f")})
        x1, x2, _ = st.columns([1, 1, 3])
        if x1.button("Delete selected"):
            ids = out[out.Delete].id.tolist()
            if ids:
                runmany("DELETE FROM expenses WHERE id=?", [(i,) for i in ids])
                st.rerun()
        x2.download_button("Download CSV", view.drop(columns="Delete").to_csv(index=False), f"expenses_{MONTH}.csv")
        st.caption(f"{len(view)} transactions, total {money(view.amount.sum())}")

# ---------- Debts ----------
with tabs[3]:
    debts = read("""SELECT d.*, COALESCE(SUM(p.amount),0) AS paid FROM debts d
                    LEFT JOIN debt_payments p ON p.debt_id=d.id GROUP BY d.id ORDER BY d.date DESC""")
    debts["outstanding"] = debts.amount - debts.paid
    lent = debts[debts.kind == "Lent"].outstanding.sum()
    borrowed = debts[debts.kind == "Borrowed"].outstanding.sum()
    k1, k2, k3 = st.columns(3)
    with k1: kpi("To receive (lent)", money(lent), "Money others owe you", TEAL)
    with k2: kpi("To pay (borrowed)", money(borrowed), "Money you owe others", CORAL)
    with k3: kpi("Net position", money(lent - borrowed), "Positive means you are owed more", SAFFRON)
    st.write("")

    a, b = st.columns(2)
    with a:
        st.subheader("New record")
        with st.form("add_debt", clear_on_submit=True):
            person = st.text_input("Person")
            kind = st.radio("Type", ["Lent", "Borrowed"], horizontal=True,
                            help="Lent: you gave money. Borrowed: you took money.")
            da, db_ = st.columns(2)
            amt = da.number_input(f"Amount ({CUR})", min_value=0.0, step=500.0)
            dd = db_.date_input("Date", value=today)
            due = st.date_input("Due date (optional)", value=None)
            note = st.text_input("Note")
            if st.form_submit_button("Save record", type="primary"):
                if not person.strip() or amt <= 0:
                    st.error("Enter a name and an amount greater than zero.")
                else:
                    run("INSERT INTO debts(person,kind,amount,date,due_date,note) VALUES(?,?,?,?,?,?)",
                        (person.strip(), kind, amt, dd.isoformat(), due.isoformat() if due else None, note))
                    st.rerun()
    with b:
        st.subheader("Record a repayment")
        open_ = debts[debts.outstanding > 0]
        if open_.empty:
            st.info("No open records. Everything is settled.")
        else:
            labels = {r.id: f"{r.person} ({r.kind}) - {money(r.outstanding)} left" for r in open_.itertuples()}
            with st.form("pay", clear_on_submit=True):
                did = st.selectbox("Record", list(labels), format_func=labels.get)
                pa = st.number_input(f"Amount received or paid ({CUR})", min_value=0.0, step=500.0)
                pd_ = st.date_input("Date ", value=today)
                if st.form_submit_button("Add repayment"):
                    left_ = float(open_[open_.id == did].outstanding.iloc[0])
                    if pa <= 0 or pa > left_:
                        st.error(f"Enter an amount between 1 and {money(left_)}.")
                    else:
                        run("INSERT INTO debt_payments(debt_id,date,amount) VALUES(?,?,?)", (did, pd_.isoformat(), pa))
                        st.rerun()

    st.subheader("All records")
    if debts.empty:
        st.info("Nothing here yet. Add the first lent or borrowed amount.")
    else:
        t = debts.copy()
        t["status"] = t.apply(lambda r: "Settled" if r.outstanding <= 0 else
                              ("Overdue" if r.due_date and r.due_date < today.isoformat() else "Open"), axis=1)
        flt = st.segmented_control("Show", ["All", "Open", "Overdue", "Settled"], default="All")
        if flt and flt != "All": t = t[t.status == flt]
        st.dataframe(t[["person", "kind", "amount", "paid", "outstanding", "date", "due_date", "status", "note"]],
                     hide_index=True, use_container_width=True)
        with st.expander("Delete a record"):
            dl = st.selectbox("Record to delete", debts.id, format_func=lambda i: f"#{i} {debts[debts.id == i].person.iloc[0]}")
            if st.button("Delete record"):
                run("DELETE FROM debt_payments WHERE debt_id=?", (dl,))
                run("DELETE FROM debts WHERE id=?", (dl,))
                st.rerun()

# ---------- Analysis ----------
with tabs[4]:
    if exp.empty:
        st.info("Add some expenses to see the analysis.")
    else:
        st.subheader("Daily spending and cumulative total")
        daily = exp.groupby("date").amount.sum().reindex(pd.date_range(f"{MONTH}-01", periods=DAYS), fill_value=0)
        fig = go.Figure()
        fig.add_bar(x=daily.index, y=daily.values, name="Daily", marker_color="#8FB8A8")
        fig.add_scatter(x=daily.index, y=daily.cumsum(), name="Cumulative", line=dict(color=TEAL, width=3), yaxis="y2")
        if total_budget:
            fig.add_scatter(x=daily.index, y=[total_budget] * DAYS, name="Budget", yaxis="y2",
                            line=dict(color=CORAL, dash="dash"))
        fig.update_layout(yaxis2=dict(overlaying="y", side="right", showgrid=False))
        st.plotly_chart(style_fig(fig, 380), use_container_width=True)

        l, r = st.columns(2)
        with l:
            st.subheader("Category breakdown")
            fig = px.treemap(exp, path=["category", "description"], values="amount", color_discrete_sequence=PALETTE)
            st.plotly_chart(style_fig(fig), use_container_width=True)
        with r:
            st.subheader("Payment methods")
            m = exp.groupby("mode").amount.sum().reset_index()
            fig = px.bar(m, x="amount", y="mode", orientation="h", color_discrete_sequence=[TEAL])
            st.plotly_chart(style_fig(fig), use_container_width=True)

        l, r = st.columns(2)
        with l:
            st.subheader("Top 5 expenses")
            top = exp.nlargest(5, "amount")[["date", "category", "description", "amount"]]
            top["date"] = top.date.dt.date
            st.dataframe(top, hide_index=True, use_container_width=True)
        with r:
            st.subheader("Spending by weekday")
            wd = exp.assign(day=exp.date.dt.day_name()).groupby("day").amount.sum()
            wd = wd.reindex(list(calendar.day_name), fill_value=0).reset_index()
            fig = px.bar(wd, x="day", y="amount", color_discrete_sequence=[SAFFRON])
            st.plotly_chart(style_fig(fig, 280), use_container_width=True)

    st.subheader("Last 6 months")
    hist = read("SELECT substr(date,1,7) AS month, SUM(amount) AS spent FROM expenses GROUP BY month ORDER BY month DESC LIMIT 6")
    if len(hist) > 1:
        hist = hist.sort_values("month")
        fig = px.line(hist, x="month", y="spent", markers=True, color_discrete_sequence=[TEAL])
        st.plotly_chart(style_fig(fig, 300), use_container_width=True)
    else:
        st.caption("Trends appear once you have more than one month of data.")
