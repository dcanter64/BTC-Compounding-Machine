"""Streamlit controls for manual local portfolio reconciliation and event audit."""

from __future__ import annotations

from decimal import Decimal
import sqlite3

import pandas as pd
import streamlit as st

from src import data_loader
from src.live_portfolio import PortfolioStore
from src.portfolio import PortfolioError


STORE_ERRORS = (PortfolioError, sqlite3.Error, OSError, ArithmeticError)


def _usd(value) -> str:
    return f"${Decimal(str(value)):,.2f}"


def render_local_portfolio(store: PortfolioStore) -> None:
    """Display actual local records separately from synthetic replay balances."""
    st.subheader("Local Portfolio — Manual Records")
    try:
        portfolio = store.portfolio()
        pending = store.pending()
        if portfolio is None:
            st.info("No actual balances have been recorded. Initialize the portfolio before the next eligible candle; a previously blocked candle will not be reissued.")
        else:
            columns = st.columns(4)
            columns[0].metric("AVAILABLE CASH (LOCAL)", _usd(portfolio.cash))
            columns[1].metric("BTC HOLDINGS (LOCAL)", f"{portfolio.btc:.8f}")
            columns[2].metric("MINIMUM CASH RESERVE", _usd(portfolio.minimum_cash))
            columns[3].metric("CORE BTC TO RETAIN", f"{portfolio.core_btc:.8f}")
            st.caption(f"Manual balance date (UTC): {portfolio.balance_date} | Local revision: {portfolio.revision}. These are user-entered records, not exchange balances.")
        revision = None if portfolio is None else portfolio.revision
        with st.expander("Initialize or reconcile local balances and reserves", expanded=portfolio is None):
            st.caption("Only saving this form or recording an actual completed fill changes local balances. Resolve a pending event before reconciling cash/BTC to avoid counting an external fill twice.")
            with st.form(f"portfolio_edit_{revision}"):
                cash = st.text_input("Available USD cash", value="" if portfolio is None else str(portfolio.cash))
                btc = st.text_input("Current BTC holdings", value="" if portfolio is None else str(portfolio.btc))
                minimum = st.text_input("Minimum USD cash reserve", value="0.00" if portfolio is None else str(portfolio.minimum_cash))
                core = st.text_input("Core BTC holdings to retain", value="0.00000000" if portfolio is None else str(portfolio.core_btc))
                if st.form_submit_button("Save local portfolio"):
                    try:
                        store.save_portfolio(
                            cash=cash, btc=btc, minimum_cash=minimum, core_btc=core,
                            expected_revision=revision, as_of=data_loader.utc_timestamp(),
                        )
                    except STORE_ERRORS as exc:
                        st.error(str(exc))
                    else:
                        st.rerun()

        if pending is not None:
            _render_pending(store, pending)

        with st.expander("Local decision audit (proposals and lifecycle)"):
            st.caption("One opportunity per completed UTC candle. Earlier records retain their original settings and resolution; refreshing or changing settings does not create another proposal.")
            rows = store.records("decisions")
            if rows:
                st.dataframe(pd.DataFrame(rows), width="stretch", hide_index=True)
            else:
                st.info("No decisions recorded.")
        with st.expander("Manually confirmed transactions and balance changes"):
            st.caption("These are locally reported external fills, not automatically executed orders.")
            transactions = store.records("transactions")
            if transactions:
                st.dataframe(pd.DataFrame(transactions), width="stretch", hide_index=True)
            else:
                st.info("No manually confirmed transactions.")
            changes = store.records("portfolio_changes")
            if changes:
                st.caption("Manual portfolio balance/reserve audit:")
                st.dataframe(pd.DataFrame(changes), width="stretch", hide_index=True)
    except STORE_ERRORS as exc:
        st.error(f"Local portfolio records unavailable: {exc}")


def _render_pending(store: PortfolioStore, pending: dict) -> None:
    event_id = pending["id"]
    st.subheader(f"Pending Record #{event_id} — Reconcile or Decline")
    st.write(
        f"Previously recorded {pending['decision_action']} proposal for {_usd(pending['proposed_amount'])}, "
        f"candle {pending['candle_date']} UTC. Reference close: {_usd(pending['reference_close'])}."
    )
    st.caption(
        "This record is not a new trading instruction. If no external transaction occurred, decline it. "
        "Only enter a fill that has already occurred and is not included in the recorded balances."
    )
    with st.form(f"actual_fill_{event_id}"):
        execution_date = st.date_input("Actual fill date (UTC)", value=data_loader.utc_day(data_loader.utc_timestamp()).date())
        price = st.text_input("Actual execution price (USD/BTC)", value="")
        qty = st.text_input("Actual BTC quantity", value="")
        fee = st.text_input("Actual USD fee", value="0.00")
        already_executed = st.checkbox("I confirm this external transaction already occurred and is not included in my recorded balances.")
        acknowledge = st.checkbox("Acknowledge any actual fill differences or reserve exception explicitly in the audit.")
        record = st.form_submit_button("Record completed transaction")
        decline = st.form_submit_button("Decline pending event")
        if record:
            if not already_executed:
                st.error("Explicitly confirm the actual external transaction before recording it.")
            else:
                try:
                    store.confirm(
                        event_id, execution_date=execution_date, price=price, quantity=qty, fee=fee,
                        acknowledge_deviation=acknowledge, as_of=data_loader.utc_timestamp(),
                    )
                except STORE_ERRORS as exc:
                    st.error(str(exc))
                else:
                    st.rerun()
        elif decline:
            try:
                store.decline(event_id, as_of=data_loader.utc_timestamp())
            except STORE_ERRORS as exc:
                st.error(str(exc))
            else:
                st.rerun()
