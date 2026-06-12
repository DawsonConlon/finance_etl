"""Personal finance dashboard, reading from the SQLite database.

Launch with:

    .venv/bin/streamlit run dashboard.py

Four sections, all driven by the date range filter in the sidebar:

1. Balances overview — total and per-account KPI cards plus a
   balance-over-time chart from the balance_snapshots history table.
2. Spending by category — donut chart and detail table of expenses.
3. Cash flow over time — monthly income vs expense bars with net line.
4. Top merchants and largest transactions.

Sign convention reminder (Plaid's, preserved through the pipeline):
positive amount = money OUT (expense), negative = money IN (income).
The dashboard flips signs only at display time so the charts read
naturally, while the underlying data stays faithful to the source.
"""

import sqlite3
from pathlib import Path

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

DATABASE_PATH = Path(__file__).resolve().parent / "data" / "finance.db"

st.set_page_config(page_title="Finance Dashboard", page_icon=None, layout="wide")


@st.cache_data(ttl=60)
def query(sql, params=()):
    """Run one SQL query against the finance database, cached for 60s.

    Args:
        sql (str): the query.
        params (tuple): query parameters.

    Returns:
        pandas.DataFrame: the result set.
    """
    conn = sqlite3.connect(DATABASE_PATH)
    try:
        return pd.read_sql_query(sql, conn, params=params)
    finally:
        conn.close()


def main():
    """Render the dashboard."""
    if not DATABASE_PATH.exists():
        st.error("No database found. Run the pipeline first: "
                 "`.venv/bin/python -m extraction`")
        st.stop()

    st.title("Personal Finance Dashboard")
    st.caption("Plaid Sandbox data via the finance ETL pipeline. "
               "Expenses are money out, income is money in.")

    # --- Sidebar: date range filter (applies to transaction sections) ---
    bounds = query("SELECT MIN(date) AS lo, MAX(date) AS hi FROM transactions")
    lo, hi = bounds.iloc[0]["lo"], bounds.iloc[0]["hi"]
    if lo is None:
        st.warning("The transactions table is empty. Run the pipeline first.")
        st.stop()

    st.sidebar.header("Filters")
    date_from, date_to = st.sidebar.date_input(
        "Date range",
        value=(pd.to_datetime(lo).date(), pd.to_datetime(hi).date()),
        min_value=pd.to_datetime(lo).date(),
        max_value=pd.to_datetime(hi).date(),
    )

    txns = query(
        """
        SELECT t.*, a.name AS account_name
        FROM transactions t
        JOIN accounts a USING (account_id)
        WHERE t.date BETWEEN ? AND ? AND t.pending = 0
        """,
        (str(date_from), str(date_to)),
    )
    expenses = txns[txns["amount"] > 0]
    income = txns[txns["amount"] < 0]

    # ------------------------------------------------------------------
    # 1. Balances overview
    # ------------------------------------------------------------------
    st.header("Balances")

    accounts = query(
        "SELECT name, type, subtype, balance_current, balance_available "
        "FROM accounts ORDER BY balance_current DESC"
    )
    # Depository money is yours; credit/loan balances are owed.
    total_assets = accounts.loc[accounts["type"].isin(["depository", "investment"]),
                                "balance_current"].sum()
    total_owed = accounts.loc[accounts["type"].isin(["credit", "loan"]),
                              "balance_current"].sum()

    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Assets (cash + investments)", f"${total_assets:,.2f}")
    c2.metric("Owed (credit + loans)", f"${total_owed:,.2f}")
    c3.metric("Net position", f"${total_assets - total_owed:,.2f}")
    c4.metric("Accounts", f"{len(accounts)}")

    snapshots = query(
        """
        SELECT s.snapshot_at_utc, a.name AS account_name, s.balance_current
        FROM balance_snapshots s
        JOIN accounts a USING (account_id)
        ORDER BY s.snapshot_at_utc
        """
    )
    left, right = st.columns([3, 2])
    with left:
        st.subheader("Balance history")
        if snapshots["snapshot_at_utc"].nunique() < 2:
            st.info("Balance history builds up one point per pipeline run. "
                    "Run the pipeline again later to see a trend.")
        fig = px.line(
            snapshots,
            x="snapshot_at_utc", y="balance_current", color="account_name",
            markers=True,
            labels={"snapshot_at_utc": "Snapshot time",
                    "balance_current": "Balance ($)",
                    "account_name": "Account"},
        )
        st.plotly_chart(fig, use_container_width=True)
    with right:
        st.subheader("Current balances")
        st.dataframe(
            accounts.rename(columns={
                "name": "Account", "type": "Type", "subtype": "Subtype",
                "balance_current": "Current ($)", "balance_available": "Available ($)",
            }),
            use_container_width=True, hide_index=True,
        )

    # ------------------------------------------------------------------
    # 2. Spending by category
    # ------------------------------------------------------------------
    st.header("Spending by category")
    if expenses.empty:
        st.info("No expenses in the selected date range.")
    else:
        by_category = (expenses.groupby("category_primary")["amount"]
                       .agg(total="sum", count="size")
                       .sort_values("total", ascending=False)
                       .reset_index())
        by_category["category_primary"] = (by_category["category_primary"]
                                           .str.replace("_", " ").str.title())
        left, right = st.columns([2, 3])
        with left:
            fig = px.pie(by_category, names="category_primary", values="total",
                         hole=0.45)
            fig.update_traces(textinfo="percent+label", showlegend=False)
            st.plotly_chart(fig, use_container_width=True)
        with right:
            display = by_category.rename(columns={
                "category_primary": "Category", "total": "Total spent ($)",
                "count": "Transactions",
            })
            display["Share"] = (display["Total spent ($)"]
                                / display["Total spent ($)"].sum() * 100
                                ).map("{:.1f}%".format)
            st.dataframe(display, use_container_width=True, hide_index=True)

    # ------------------------------------------------------------------
    # 3. Cash flow over time
    # ------------------------------------------------------------------
    st.header("Cash flow")
    if txns.empty:
        st.info("No transactions in the selected date range.")
    else:
        flow = txns.copy()
        flow["month"] = pd.to_datetime(flow["date"]).dt.to_period("M").astype(str)
        monthly = flow.groupby("month").apply(
            lambda g: pd.Series({
                "Expenses": g.loc[g["amount"] > 0, "amount"].sum(),
                "Income": -g.loc[g["amount"] < 0, "amount"].sum(),
            }),
        ).reset_index()
        monthly["Net"] = monthly["Income"] - monthly["Expenses"]

        fig = go.Figure()
        fig.add_bar(x=monthly["month"], y=monthly["Income"], name="Income")
        fig.add_bar(x=monthly["month"], y=monthly["Expenses"], name="Expenses")
        fig.add_scatter(x=monthly["month"], y=monthly["Net"], name="Net",
                        mode="lines+markers")
        fig.update_layout(barmode="group",
                          yaxis_title="Amount ($)", xaxis_title="Month")
        st.plotly_chart(fig, use_container_width=True)

        k1, k2, k3 = st.columns(3)
        k1.metric("Total income", f"${monthly['Income'].sum():,.2f}")
        k2.metric("Total expenses", f"${monthly['Expenses'].sum():,.2f}")
        k3.metric("Net", f"${monthly['Net'].sum():,.2f}")

    # ------------------------------------------------------------------
    # 4. Top merchants and largest transactions
    # ------------------------------------------------------------------
    st.header("Merchants and transactions")
    left, right = st.columns(2)
    with left:
        st.subheader("Top merchants by spend")
        if expenses.empty:
            st.info("No expenses in range.")
        else:
            merchants = (expenses
                         .assign(merchant=expenses["merchant_name"]
                                 .fillna(expenses["name"]))
                         .groupby("merchant")["amount"]
                         .agg(total="sum", count="size")
                         .sort_values("total", ascending=False)
                         .head(10)
                         .reset_index()
                         .rename(columns={"merchant": "Merchant",
                                          "total": "Total spent ($)",
                                          "count": "Visits"}))
            st.dataframe(merchants, use_container_width=True, hide_index=True)
    with right:
        st.subheader("Largest transactions")
        if txns.empty:
            st.info("No transactions in range.")
        else:
            largest = (txns
                       .assign(abs_amount=txns["amount"].abs(),
                               direction=txns["amount"].map(
                                   lambda a: "Expense" if a > 0 else "Income"))
                       .sort_values("abs_amount", ascending=False)
                       .head(10)
                       [["date", "name", "amount", "direction", "account_name"]]
                       .rename(columns={"date": "Date", "name": "Description",
                                        "amount": "Amount ($)",
                                        "direction": "Direction",
                                        "account_name": "Account"}))
            st.dataframe(largest, use_container_width=True, hide_index=True)


main()
