"""Streamlit dashboard for the BTC Compounding Machine."""

from __future__ import annotations

import logging
import json

import matplotlib.pyplot as plt
import pandas as pd
import streamlit as st

from config import (
    BACKTEST_MIN_TRAINING_OBSERVATIONS,
    BACKTEST_START_DATE,
    BACKTEST_STARTING_BTC,
    BACKTEST_STARTING_CASH,
    DEFAULT_BUY_AMOUNT,
    DEFAULT_BUY_THRESHOLD,
    DEFAULT_SELL_AMOUNT,
    DEFAULT_SELL_THRESHOLD,
    LIVE_PORTFOLIO_PATH,
)
from src.backtest import BacktestConfig, run_backtest
from src.charts import create_backtest_performance_figure, create_btc_log_trend_figure
from src.dashboard import build_current_dashboard_state, gate_live_decision
from src.data_loader import (
    MarketDataSnapshot, expected_completed_date, load_market_data, utc_day, utc_timestamp,
)
from src.decision import RuleDecision, UNAVAILABLE
from src.live_portfolio import PortfolioDecision, PortfolioStore, ZERO
from src.portfolio_ui import STORE_ERRORS, render_local_portfolio
from src.signals import BUY, SELL
from src.trend_model import TrendCalculationError, fit_log_trend


LOGGER = logging.getLogger(__name__)


st.set_page_config(page_title="BTC Compounding Machine", page_icon="BTC", layout="wide")


@st.cache_data(ttl=900, max_entries=1, show_spinner=False)
def cached_market_data(utc_date: str):
    """UTC date in the cache key forces a new fetch at the daily boundary."""
    return load_market_data()


@st.cache_data(ttl=3600, max_entries=32, show_spinner=False)
def cached_current_state(price_data, buy_threshold, sell_threshold, buy_amount, sell_amount):
    """Cache the authoritative daily model and current rule decision."""
    return build_current_dashboard_state(
        price_data, buy_threshold, sell_threshold, buy_amount, sell_amount,
        min_training_observations=BACKTEST_MIN_TRAINING_OBSERVATIONS,
    )


@st.cache_data(ttl=3600, max_entries=32, show_spinner=False)
def cached_backtest(price_data, config: BacktestConfig):
    """Recompute only when data or user strategy settings change."""
    return run_backtest(price_data, config)


def _currency(value: float | None) -> str:
    return "N/A" if value is None else f"${value:,.2f}"


def _percent(value: float) -> str:
    return f"{value:.2%}"


def _decision_message(rule: RuleDecision, decision: PortfolioDecision) -> None:
    if decision.action in (BUY, SELL):
        st.warning(f"PORTFOLIO DECISION: {decision.action} PROPOSAL — feasible at reference close; not executed")
    elif decision.action == UNAVAILABLE:
        st.warning("PORTFOLIO DECISION: UNAVAILABLE")
    else:
        st.info("PORTFOLIO DECISION: HOLD — no new action")
    st.write(decision.reason)
    candle = "None" if rule.date is None else rule.date.date().isoformat()
    st.caption(
        f"Evaluated candle date (UTC): {candle} | "
        f"Audit record: {decision.record_id if decision.record_id is not None else 'None'} | "
        "Local portfolio records only; no order is placed."
    )
    if decision.estimated_quantity is not None:
        st.caption(f"Estimated BTC quantity at the reference close: {decision.estimated_quantity:.8f}. Actual fill price, quantity and USD fees must be reconciled manually.")


def _timestamp(value) -> str:
    return "Unknown" if value is None else value.strftime("%Y-%m-%d %H:%M:%S UTC")


def _data_quality_panel(snapshot: MarketDataSnapshot, decision: RuleDecision) -> None:
    now = decision.evaluated_at
    latest = snapshot.latest_completed_date
    issue = snapshot.decision_issue(now)
    columns = st.columns(3)
    columns[0].metric("DATA STATUS", "READY" if issue is None else "BLOCKED")
    columns[1].metric("EXPECTED CLOSED DAY (UTC)", expected_completed_date(now).date().isoformat())
    columns[2].metric("LATEST HISTORICAL DAY (UTC)", "None" if latest is None else latest.date().isoformat())
    st.caption(f"Source: {snapshot.source} | Data origin: {snapshot.status}")
    st.caption(f"Last successful refresh: {_timestamp(snapshot.last_successful_refresh)} | Last check: {_timestamp(snapshot.checked_at)} | Decision evaluated: {_timestamp(now)}")
    if issue:
        st.warning(f"Data quality gate: {issue}")


def _historical_only_view(snapshot: MarketDataSnapshot, buy_threshold, sell_threshold) -> None:
    if snapshot.history.empty:
        return
    with st.expander("Historical-only valuation — descriptive only"):
        st.caption("Validated older completed observations only. Not a current decision or execution history.")
        try:
            trend = fit_log_trend(snapshot.history)
        except TrendCalculationError as exc:
            st.info(f"Historical chart unavailable: {exc}")
            return
        figure = create_btc_log_trend_figure(
            trend.data, residual_sigma=trend.residual_standard_deviation,
            buy_threshold=buy_threshold, sell_threshold=sell_threshold,
            title="Historical BTC Valuation (Descriptive Only)",
        )
        st.pyplot(figure, width="stretch")
        plt.close(figure)


def main() -> None:
    st.title("BTC Compounding Machine")
    st.caption("Buy weakness. Sell strength. Sell less than you buy.")

    with st.sidebar:
        st.header("Compounding Settings")
        buy_threshold = st.number_input(
            "BUY threshold (sigma)", value=DEFAULT_BUY_THRESHOLD, min_value=-5.0,
            max_value=4.9, step=0.1, format="%.2f",
        )
        sell_threshold = st.number_input(
            "SELL threshold (sigma)", value=DEFAULT_SELL_THRESHOLD, min_value=-4.9,
            max_value=5.0, step=0.1, format="%.2f",
        )
        buy_amount = st.number_input(
            "BUY amount (USD)", value=DEFAULT_BUY_AMOUNT, min_value=1.0,
            max_value=1_000_000_000.0, step=100.0, format="%.2f",
        )
        sell_amount = st.number_input(
            "SELL amount (USD)", value=DEFAULT_SELL_AMOUNT, min_value=1.0,
            max_value=1_000_000_000.0, step=100.0, format="%.2f",
        )
        if sell_amount >= buy_amount:
            st.warning("The selected SELL amount is not smaller than the BUY amount; strategy settings are unchanged.")
        st.divider()
        st.caption("Historical replay funding, dates, reserves, and cost assumptions are configured independently in the backtest section below.")

    if buy_threshold >= sell_threshold:
        st.error("The BUY threshold must be strictly lower than the SELL threshold.")
        return

    render_market_dashboard(buy_threshold, sell_threshold, buy_amount, sell_amount)


@st.fragment(run_every=60.0)
def render_market_dashboard(buy_threshold, sell_threshold, buy_amount, sell_amount) -> None:
    # Periodic reruns recheck the date even without user interaction. The fetch
    # cache expires after 15 minutes and is keyed to the current UTC date.
    if st.button("Refresh market data"):
        cached_market_data.clear()
    with st.spinner("Loading validated completed BTC candles..."):
        snapshot = cached_market_data(utc_day(utc_timestamp()).date().isoformat())
    price_data = snapshot.history
    current_state = None
    model_error = None
    if snapshot.decision_issue(utc_timestamp()) is None:
        try:
            with st.spinner("Evaluating entry-only rules using prior daily prices..."):
                current_state = cached_current_state(
                    price_data, buy_threshold, sell_threshold, buy_amount, sell_amount
                )
        except ValueError as exc:
            LOGGER.exception("Unable to calculate the authoritative model")
            model_error = str(exc)
    # Check again at publication: a fetch or model run can straddle midnight.
    rule = gate_live_decision(
        snapshot, None if current_state is None else current_state.decision,
        buy_threshold, sell_threshold, as_of=utc_timestamp(), model_error=model_error,
    )
    store = None
    try:
        store = PortfolioStore(LIVE_PORTFOLIO_PATH)
        decision = store.evaluate(
            rule, buy_amount=buy_amount, sell_amount=sell_amount,
            min_training_observations=BACKTEST_MIN_TRAINING_OBSERVATIONS, as_of=utc_timestamp(),
        )
    except STORE_ERRORS as exc:
        LOGGER.exception("Unable to evaluate local portfolio and audit")
        decision = PortfolioDecision(UNAVAILABLE, ZERO, f"Local portfolio or decision audit unavailable: {exc}", "unavailable")
    st.subheader("Latest Portfolio Decision")
    _data_quality_panel(snapshot, rule)
    _decision_message(rule, decision)
    decision_columns = st.columns(5)
    decision_columns[0].metric("VALUATION ZONE", {"BUY": "BUY zone", "SELL": "SELL zone", "HOLD": "Normal range"}.get(rule.zone, "N/A"))
    decision_columns[1].metric("PREVIOUS ZONE", {"BUY": "BUY zone", "SELL": "SELL zone", "HOLD": "Normal range"}.get(rule.previous_zone, "N/A"))
    decision_columns[2].metric("RULE THRESHOLD ENTRY", rule.event or "None")
    decision_columns[3].metric("PROPOSED AMOUNT", _currency(decision.amount))
    decision_columns[4].metric("AUDIT STATUS", decision.status.upper())
    if decision.action in (BUY, SELL):
        st.caption("Funding check: PASSED at the validated reference close (estimated quantity; actual fees and execution price not yet known).")
    elif decision.status == "blocked":
        st.caption("Funding check: BLOCKED — no new transaction proposed.")
    else:
        st.caption("Funding check: no new authorization; see decision reason and stored lifecycle.")
    if store is not None:
        render_local_portfolio(store)
    if rule.action == UNAVAILABLE:
        _historical_only_view(snapshot, buy_threshold, sell_threshold)
        if len(price_data) > BACKTEST_MIN_TRAINING_OBSERVATIONS:
            render_historical_backtest(price_data, buy_threshold, sell_threshold, buy_amount, sell_amount)
        return

    st.subheader("Valuation — Prior-Close-Only Model")
    metric_columns = st.columns(4)
    metric_columns[0].metric("BTC CLOSE", _currency(rule.close))
    metric_columns[1].metric("LOG TREND", _currency(rule.trend_price))
    metric_columns[2].metric("CURRENT Z-SCORE", f"{rule.z_score:+.2f} sigma")
    metric_columns[3].metric("PORTFOLIO ACTION", decision.action)
    st.caption(
        "The decision, valuation and historical signal events all use the same "
        "expanding regression fitted only to closes before each evaluated day."
    )

    st.subheader("Selected Threshold Prices")
    threshold_columns = st.columns(2)
    threshold_columns[0].metric(
        f"BUY LEVEL ({buy_threshold:+.2f} sigma)",
        _currency(rule.buy_threshold_price),
        f"Distance: {rule.distance_to_buy:+.2f} sigma",
    )
    threshold_columns[1].metric(
        f"SELL LEVEL ({sell_threshold:+.2f} sigma)",
        _currency(rule.sell_threshold_price),
        f"Distance: {rule.distance_to_sell:+.2f} sigma",
    )
    st.caption("Indicative thresholds from the evaluated day's model, not guaranteed execution prices.")

    st.subheader("Historical Rule Events — Prior-Close-Only Trend")
    actionable_history = current_state.signal_history
    trend_figure = create_btc_log_trend_figure(
        actionable_history,
        signal_events=current_state.signal_events,
        residual_sigma=actionable_history["residual_standard_deviation"],
        buy_threshold=buy_threshold,
        sell_threshold=sell_threshold,
        title="BTC Price vs Prior-Close-Only Log Trend",
    )
    st.pyplot(trend_figure, width="stretch")
    plt.close(trend_figure)
    with st.expander("Historical rule-event records (not executed trades)"):
        if current_state.signal_events.empty:
            st.info("No threshold entries in the eligible model history.")
        else:
            st.dataframe(current_state.signal_events, width="stretch", hide_index=True)

    if current_state.retrospective_trend is not None:
        with st.expander("Retrospective valuation chart — descriptive only"):
            st.caption("Fit to the complete supplied history, including later prices. Not a decision or execution history.")
            retrospective = current_state.retrospective_trend
            retrospective_figure = create_btc_log_trend_figure(
                retrospective.data,
                residual_sigma=retrospective.residual_standard_deviation,
                buy_threshold=buy_threshold,
                sell_threshold=sell_threshold,
                title="Retrospective BTC Valuation (Descriptive Only)",
            )
            st.pyplot(retrospective_figure, width="stretch")
            plt.close(retrospective_figure)

    render_historical_backtest(price_data, buy_threshold, sell_threshold, buy_amount, sell_amount)


def render_historical_backtest(price_data, buy_threshold, sell_threshold, buy_amount, sell_amount):
    st.subheader("Historical Backtest — Simulation Only")
    st.caption("These controls cannot change your recorded actual cash, BTC, reserves, or manual transaction history.")
    earliest = pd.Timestamp(price_data["date"].min()).date()
    latest = pd.Timestamp(price_data["date"].max()).date()
    default_start = min(max(pd.Timestamp(BACKTEST_START_DATE).date(), earliest), latest)
    with st.expander("Simulation settings — capital, dates, costs and funding", expanded=True):
        dates = st.columns(3)
        start = dates[0].date_input("Replay start (UTC)", value=default_start, min_value=earliest, max_value=latest)
        use_latest = dates[1].checkbox("Use latest completed candle", value=True)
        end = None if use_latest else dates[2].date_input("Replay end (UTC)", value=latest, min_value=earliest, max_value=latest)
        balances = st.columns(4)
        cash = balances[0].number_input("Simulation starting cash (USD)", min_value=0.0, value=BACKTEST_STARTING_CASH, step=100.0)
        btc = balances[1].number_input("Simulation starting BTC", min_value=0.0, value=BACKTEST_STARTING_BTC, step=0.01, format="%.8f")
        reserve = balances[2].number_input("Simulation minimum cash (USD)", min_value=0.0, value=0.0, step=100.0)
        core = balances[3].number_input("Simulation core BTC", min_value=0.0, value=0.0, step=0.01, format="%.8f")
        costs = st.columns(3)
        fee = costs[0].number_input("Trading fee (bps per fill)", min_value=0.0, max_value=9999.0, value=0.0, step=1.0)
        spread = costs[1].number_input("Full bid-ask spread (bps)", min_value=0.0, max_value=19999.0, value=0.0, step=1.0)
        slippage = costs[2].number_input("Adverse slippage (bps per fill)", min_value=0.0, max_value=9999.0, value=0.0, step=1.0)
        funding = st.columns(2)
        contribution = funding[0].number_input("Recurring cash contribution (USD)", min_value=0.0, value=0.0, step=100.0)
        frequency = funding[1].selectbox("Contribution frequency (UTC)", ["monthly", "weekly"])
        st.caption("Monthly: first calendar day; weekly: Monday. Deposits arrive before open fills, strictly after the first actionable day. Zero bps and zero contributions preserve the baseline mode.")
    config = BacktestConfig(
        starting_date=start.isoformat(), ending_date=None if end is None else end.isoformat(),
        starting_cash=cash, starting_btc=btc, minimum_cash=reserve, core_btc=core,
        buy_threshold=buy_threshold, sell_threshold=sell_threshold,
        buy_amount=buy_amount, sell_amount=sell_amount,
        fee_bps=fee, spread_bps=spread, slippage_bps=slippage,
        contribution_amount=contribution, contribution_frequency=frequency,
        min_training_observations=BACKTEST_MIN_TRAINING_OBSERVATIONS,
    )
    try:
        with st.spinner("Running no-look-ahead historical backtest..."):
            backtest = cached_backtest(price_data, config)
    except ValueError:
        LOGGER.exception("Unable to run the backtest")
        st.error("Unable to run the backtest with these dates, capital or cost settings. Check that dates are ordered, there is enough training history, starting capital is positive, and costs are below 100%.")
        return

    summary = backtest.summary
    st.subheader("Synthetic Backtest Summary")
    portfolio_columns = st.columns(4)
    portfolio_columns[0].metric("ENDING BTC", f"{summary['ending_btc_holdings']:.6f} BTC")
    portfolio_columns[1].metric("ENDING CASH", _currency(summary["ending_cash"]))
    portfolio_columns[2].metric("ENDING VALUE", _currency(summary["ending_portfolio_value"]))
    portfolio_columns[3].metric("FLOW-ADJUSTED RETURN", _percent(summary["total_return"]))

    funding_columns = st.columns(4)
    funding_columns[0].metric("STARTING CAPITAL", _currency(summary["initial_capital"]))
    funding_columns[1].metric("EXTERNAL CONTRIBUTIONS", _currency(summary["total_contributions"]))
    funding_columns[2].metric("NET GAIN (EXCL. DEPOSITS)", _currency(summary["net_gain_usd"]))
    funding_columns[3].metric("MAX DRAWDOWN (FLOW-ADJ.)", _percent(summary["maximum_drawdown"]))
    accumulation = st.columns(4)
    accumulation[0].metric("NET BTC ACCUMULATED", f"{summary['net_btc_accumulated']:+.8f}")
    accumulation[1].metric("NET CASH FROM TRIMS", _currency(summary["net_cash_from_trimming"]))
    accumulation[2].metric("AVERAGE CASH EXPOSURE", _percent(summary["average_cash_exposure"]))
    accumulation[3].metric("DAYS WITHOUT A TRADE", _percent(summary["no_trade_fraction"]))
    st.caption(
        f"BTC purchased: {summary['btc_purchased']:.8f}; BTC sold: {summary['btc_sold']:.8f}. "
        f"Implementation costs: {_currency(summary['total_execution_cost_usd'])} (fees {_currency(summary['total_fees_usd'])}, spread {_currency(summary['total_spread_cost_usd'])}, slippage {_currency(summary['total_slippage_cost_usd'])}). "
        f"Rule entries: {summary['actionable_events']}. Executed: {summary['total_buy_transactions']} BUY, "
        f"{summary['total_sell_transactions']} SELL. Skipped exact-dollar events: "
        f"{summary['skipped_events']} ({summary['signal_blocked_events']} at signal, {summary['fill_blocked_events']} at fill); unfilled at cutoff: {summary['unexecuted_signals']}."
    )

    st.subheader("Matched-Funding Benchmark Comparison")
    st.caption(f"All portfolios start with {_currency(summary['initial_capital'])} equivalent capital and receive {_currency(summary['total_contributions'])} external cash. TWR and drawdown exclude the effect of deposits.")
    st.dataframe(pd.DataFrame([
        {"Portfolio": "Compounding Machine", "Ending value": _currency(summary["ending_portfolio_value"]), "Net gain": _currency(summary["net_gain_usd"]), "Time-weighted return": _percent(summary["total_return"]), "Max drawdown": _percent(summary["maximum_drawdown"]), "Ending BTC": f"{summary['ending_btc_holdings']:.8f}"},
        {"Portfolio": "Full BTC buy-and-hold", "Ending value": _currency(summary["benchmark_ending_value"]), "Net gain": _currency(summary["benchmark_net_gain_usd"]), "Time-weighted return": _percent(summary["benchmark_total_return"]), "Max drawdown": _percent(summary["benchmark_maximum_drawdown"]), "Ending BTC": f"{summary['benchmark_ending_btc']:.8f}"},
        {"Portfolio": "Matched passive cash/BTC", "Ending value": _currency(summary["passive_ending_value"]), "Net gain": _currency(summary["passive_net_gain_usd"]), "Time-weighted return": _percent(summary["passive_total_return"]), "Max drawdown": _percent(summary["passive_maximum_drawdown"]), "Ending BTC": f"{summary['passive_ending_btc']:.8f}"},
    ]), hide_index=True, width="stretch")
    performance_figure = create_backtest_performance_figure(backtest.daily_values)
    st.pyplot(performance_figure, width="stretch")
    plt.close(performance_figure)

    st.subheader("Simulated Transaction History")
    if backtest.simulation.ledger.empty:
        st.info("No historical events could be funded with the selected backtest capital.")
    else:
        st.dataframe(backtest.simulation.ledger, width="stretch", hide_index=True)
    with st.expander("Skipped and unfilled event audit", expanded=True):
        st.caption("Skipped rows show hypothetical amounts and costs only; they did not change portfolio balances.")
        if backtest.simulation.skipped_events.empty:
            st.info("No funding or reserve blocks.")
        else:
            st.dataframe(backtest.simulation.skipped_events, width="stretch", hide_index=True)
        if not backtest.unexecuted_signal_events.empty:
            st.dataframe(backtest.unexecuted_signal_events, width="stretch", hide_index=True)
    with st.expander("Reproducible simulation reports"):
        st.json(summary["metadata"])
        st.download_button("Download summary JSON", json.dumps(summary, indent=2), file_name="backtest_summary.json", mime="application/json")
        st.download_button("Download executed ledger CSV", backtest.simulation.ledger.to_csv(index=False), file_name="backtest_ledger.csv", mime="text/csv")
        st.download_button("Download skipped events CSV", backtest.simulation.skipped_events.to_csv(index=False), file_name="backtest_skipped_events.csv", mime="text/csv")
        st.download_button("Download daily valuations CSV", backtest.daily_values.to_csv(index=False), file_name="backtest_daily_values.csv", mime="text/csv")

    with st.expander("Backtest assumptions and limitations"):
        st.markdown(
            "- Same prior-close-only trend and entry-event rules as the decision panel.\n"
            "- Crossings are found before filtering to the replay start; earlier events are not replayed.\n"
            "- Only completed UTC candles and simulation balances/reserves are used; local records are separate.\n"
            "- Eligibility is checked at signal close, then at the next open after scheduled deposits, with adverse spread/slippage and fees. Blocked signals are not retried.\n"
            "- Full BTC benchmark invests starting cash at the first actionable close and identical contributions at open, inclusive of modeled costs. Matched passive retains starting cash/BTC and holds contributions in cash.\n"
            "- Trade dollar amounts are gross, fees are separate. Return and drawdown use a time-weighted index that splits returns at contribution-time opens.\n"
            "- Taxes, market liquidity limits, and exchange outages are not modeled. Costs are illustrative assumptions, not live quotes.\n"
            "- Historical performance does not guarantee future results."
        )


if __name__ == "__main__":
    main()
