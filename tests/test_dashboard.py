"""Point-in-time decision and dashboard/backtest consistency tests."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from src.backtest import BacktestConfig, BacktestError, run_backtest
from src.dashboard import build_current_dashboard_state
from src.decision import UNAVAILABLE
from src.signals import BUY, HOLD, SELL


WARMUP = 5
BUY_THRESHOLD = -1.5
SELL_THRESHOLD = 2.0


def rule_prices(target_z_scores=(0, -2, -2.2, 0, -2.1, 2.5, 2.6, 0, 2.3)):
    """Construct positive closes with chosen z-scores under the prior-only model."""
    log_prices = list(10 + 0.01 * np.arange(WARMUP) + np.array([0.04, -0.03, 0.06, -0.05, 0.02]))
    for z in target_z_scores:
        time = np.arange(len(log_prices), dtype=float)
        slope, intercept = np.polyfit(time, log_prices, 1)
        sigma = np.std(np.asarray(log_prices) - (intercept + slope * time), ddof=0)
        log_prices.append(intercept + slope * len(log_prices) + z * sigma)
    close = np.exp(log_prices)
    return pd.DataFrame({
        "date": pd.date_range("2017-01-01", periods=len(close), freq="D"),
        "open": close,
        "close": close,
    })


def ohlcv_rule_prices(target_z_scores=(0, -2)):
    prices = rule_prices(target_z_scores)
    prices["high"] = prices["close"] * 1.01
    prices["low"] = prices["close"] * 0.99
    prices["volume"] = 1000.0
    return prices


def dashboard(prices):
    return build_current_dashboard_state(
        prices, BUY_THRESHOLD, SELL_THRESHOLD, 750, 250,
        min_training_observations=WARMUP,
    )


def replay(prices, starting_date):
    return run_backtest(prices, BacktestConfig(
        starting_date=starting_date, starting_cash=10000, starting_btc=1,
        buy_threshold=BUY_THRESHOLD, sell_threshold=SELL_THRESHOLD,
        buy_amount=750, sell_amount=250, min_training_observations=WARMUP,
    ))


def test_dashboard_levels_use_latest_prior_only_fit():
    state = dashboard(rule_prices())
    latest = state.signal_history.iloc[-1]
    decision = state.decision
    sigma = latest["residual_standard_deviation"]
    predicted = latest["predicted_log_price"]

    assert decision.close == latest["close"]
    assert decision.zone == latest["signal"]
    assert decision.trend_price == latest["trend_price"]
    assert decision.buy_threshold_price == pytest.approx(np.exp(predicted - 1.5 * sigma))
    assert decision.sell_threshold_price == pytest.approx(np.exp(predicted + 2.0 * sigma))
    assert decision.distance_to_buy == pytest.approx(latest["z_score"] + 1.5)
    assert decision.distance_to_sell == pytest.approx(2.0 - latest["z_score"])
    assert decision.buy_threshold_price < decision.trend_price < decision.sell_threshold_price
    assert state.retrospective_trend.residual_standard_deviation != pytest.approx(sigma)


@pytest.mark.parametrize(
    "eligible_count,zone,previous,event,action,amount,reason",
    [
        (1, HOLD, None, None, HOLD, 0, "First eligible"),
        (2, BUY, HOLD, BUY, BUY, 750, "New entry"),
        (3, BUY, BUY, None, HOLD, 0, "Still inside the BUY zone"),
        (4, HOLD, BUY, None, HOLD, 0, "Between the selected thresholds"),
        (5, BUY, HOLD, BUY, BUY, 750, "New entry"),
        (6, SELL, BUY, SELL, SELL, 250, "New entry"),
        (7, SELL, SELL, None, HOLD, 0, "Still inside the SELL zone"),
        (8, HOLD, SELL, None, HOLD, 0, "Between the selected thresholds"),
        (9, SELL, HOLD, SELL, SELL, 250, "New entry"),
    ],
)
def test_rule_decision_explains_crossings_and_held_zones(eligible_count, zone, previous, event, action, amount, reason):
    prices = rule_prices().iloc[:WARMUP + eligible_count]
    state = dashboard(prices)
    decision = state.decision
    assert decision.date == prices["date"].iloc[-1]
    assert (decision.zone, decision.previous_zone, decision.event, decision.action) == (zone, previous, event, action)
    assert decision.proposed_amount == amount
    assert reason in decision.reason


def test_first_eligible_row_inside_buy_zone_is_not_a_crossing():
    state = dashboard(rule_prices((-2,)))
    assert state.decision.zone == BUY
    assert state.decision.action == HOLD
    assert state.decision.event is None
    assert state.signal_events.empty


def test_insufficient_history_has_no_proposed_action():
    prices = rule_prices().iloc[:WARMUP]
    state = dashboard(prices)
    assert state.decision.action == UNAVAILABLE
    assert state.decision.zone is None
    assert state.decision.z_score is None
    assert state.decision.proposed_amount == 0
    assert "warm-up" in state.decision.reason
    assert state.signal_history.empty and state.signal_events.empty
    with pytest.raises(BacktestError, match="No actionable dates"):
        replay(prices, prices["date"].iloc[0])


@pytest.mark.parametrize("offset", [0, 1, 2, 4, 5, 8])
def test_dashboard_and_replay_agree_after_start_date_filter(offset):
    prices = rule_prices()
    start = prices["date"].iloc[WARMUP + offset]
    state = dashboard(prices)
    result = replay(prices, start)
    expected_history = state.signal_history.loc[state.signal_history["date"] >= start].reset_index(drop=True)
    expected_events = state.signal_events.loc[state.signal_events["date"] >= start].reset_index(drop=True)
    pd.testing.assert_frame_equal(result.signal_history, expected_history)
    pd.testing.assert_frame_equal(result.signal_events, expected_events)
    assert result.signal_history.iloc[-1]["signal"] == state.decision.zone
    expected_event = expected_events.loc[expected_events["date"] == state.decision.date]
    assert state.decision.event == (expected_event.iloc[0]["signal"] if not expected_event.empty else None)


def test_replay_start_on_crossing_preserves_event_but_in_zone_start_does_not_reissue_it():
    prices = rule_prices()
    crossing = prices["date"].iloc[WARMUP + 1]
    held_day = prices["date"].iloc[WARMUP + 2]
    crossing_result = replay(prices, crossing)
    assert crossing_result.signal_events.iloc[0]["date"] == crossing
    assert crossing_result.execution_events.iloc[0]["date"] == held_day
    held_result = replay(prices, held_day)
    assert not (held_result.signal_events["date"] == held_day).any()
    assert not (held_result.execution_events["signal_date"] < held_day).any()


def test_appending_future_observations_cannot_repaint_prior_rule_events():
    prices = rule_prices()
    prefix = prices.iloc[:-2]
    early = dashboard(prefix)
    full = dashboard(prices)
    cutoff = prefix["date"].iloc[-1]
    pd.testing.assert_frame_equal(
        early.signal_history.reset_index(drop=True),
        full.signal_history.loc[full.signal_history["date"] <= cutoff].reset_index(drop=True),
    )
    pd.testing.assert_frame_equal(
        early.signal_events.reset_index(drop=True),
        full.signal_events.loc[full.signal_events["date"] <= cutoff].reset_index(drop=True),
    )


def test_earliest_eligible_fit_in_replay_and_dashboard_matches_when_start_precedes_warmup():
    prices = rule_prices()
    state = dashboard(prices)
    result = replay(prices, prices["date"].iloc[0])
    pd.testing.assert_frame_equal(result.signal_history, state.signal_history.reset_index(drop=True))
    pd.testing.assert_frame_equal(result.signal_events, state.signal_events.reset_index(drop=True))


@pytest.mark.parametrize(
    "target_z,expected_status,expected_zone,expected_entry,expected_amount,reason",
    [
        ((0, -2), "BUY PROPOSAL", "BUY zone", "BUY", "$1,000.00", "New entry"),
        ((0, -2, -2.2), "HOLD", "BUY zone", "None", "$0.00", "Still inside the BUY zone"),
        ((0, 2.5), "SELL PROPOSAL", "SELL zone", "SELL", "$500.00", "New entry"),
        ((0, 2.5, 2.6), "HOLD", "SELL zone", "None", "$0.00", "Still inside the SELL zone"),
        ((), "UNAVAILABLE", "N/A", "None", "$0.00", "warm-up"),
    ],
)
def test_streamlit_dashboard_shows_rule_decision_and_zone_separately(
    monkeypatch, tmp_path, target_z, expected_status, expected_zone, expected_entry, expected_amount, reason
):
    import config
    import streamlit as st
    from pathlib import Path
    from streamlit.testing.v1 import AppTest
    from src import data_loader
    from src.live_portfolio import PortfolioStore

    prices = ohlcv_rule_prices(target_z)
    now = (prices["date"].iloc[-1] + pd.DateOffset(days=1, hours=1)).tz_localize("UTC")
    real_utc_timestamp = data_loader.utc_timestamp
    monkeypatch.setattr(data_loader, "utc_timestamp", lambda value=None: real_utc_timestamp(now if value is None else value))
    monkeypatch.setattr(data_loader, "HISTORY_START", prices["date"].iloc[0].date().isoformat())
    monkeypatch.setattr(config, "BACKTEST_MIN_TRAINING_OBSERVATIONS", WARMUP)
    monkeypatch.setattr(config, "BACKTEST_START_DATE", prices["date"].iloc[0].date().isoformat())
    path = tmp_path / "portfolio.sqlite3"
    monkeypatch.setattr(config, "LIVE_PORTFOLIO_PATH", path)
    PortfolioStore(path).save_portfolio(cash=2000, btc=".1", minimum_cash=500, core_btc=".01", expected_revision=None, as_of=now)
    snapshot = data_loader.load_market_data(tmp_path / "btc.csv", downloader=lambda *_: prices, as_of=now)
    monkeypatch.setattr(data_loader, "load_market_data", lambda: snapshot)
    st.cache_data.clear()
    try:
        app = AppTest.from_file(str(Path(__file__).resolve().parents[1] / "app.py"), default_timeout=30).run()
        assert not app.exception
        messages = [element.value for element in [*app.info, *app.warning]]
        assert any(f"PORTFOLIO DECISION: {expected_status}" in message for message in messages)
        metrics = {metric.label: metric.value for metric in app.metric}
        assert metrics["VALUATION ZONE"] == expected_zone
        assert metrics["RULE THRESHOLD ENTRY"] == expected_entry
        assert metrics["PROPOSED AMOUNT"] == expected_amount
        assert metrics["DATA STATUS"] == "READY"
        assert metrics["EXPECTED CLOSED DAY (UTC)"] == str(prices["date"].iloc[-1].date())
        assert any(reason in item.value for item in app.markdown)
        assert any("Last successful refresh:" in item.value and "Decision evaluated:" in item.value for item in app.caption)
        if target_z:
            assert any("descriptive only" in expander.label for expander in app.expander)
    finally:
        st.cache_data.clear()


def test_live_gate_blocks_unfinished_crossing_until_after_midnight(monkeypatch, tmp_path):
    from src import data_loader
    from src.dashboard import gate_live_decision

    prices = ohlcv_rule_prices((0, -2))
    last = prices["date"].iloc[-1].tz_localize("UTC")
    before = last + pd.DateOffset(hours=23, minutes=59)
    after = last + pd.DateOffset(days=1)
    monkeypatch.setattr(data_loader, "HISTORY_START", prices["date"].iloc[0].date().isoformat())
    path = tmp_path / "btc.csv"
    partial = data_loader.load_market_data(path, downloader=lambda *_: prices, as_of=before)
    initial = dashboard(partial.history).decision
    decision = gate_live_decision(partial, initial, BUY_THRESHOLD, SELL_THRESHOLD, as_of=before)
    assert decision.action == HOLD and decision.event is None and decision.proposed_amount == 0
    assert decision.date == last.tz_localize(None) - pd.DateOffset(days=1)
    blocked = gate_live_decision(partial, initial, BUY_THRESHOLD, SELL_THRESHOLD, as_of=after)
    assert blocked.action == UNAVAILABLE and blocked.proposed_amount == 0 and blocked.event is None
    closed = data_loader.load_market_data(path, downloader=lambda *_: prices, as_of=after)
    final = gate_live_decision(closed, dashboard(closed.history).decision, BUY_THRESHOLD, SELL_THRESHOLD, as_of=after)
    assert final.action == BUY and final.event == BUY and final.proposed_amount == 750
    assert final.evaluated_at == after


@pytest.mark.parametrize(
    "initial_log_price,daily_log_growth",
    [(0.0, 0.0), (10.0, 0.01)],
    ids=["constant", "exponential"],
)
def test_fresh_data_with_unusable_model_variance_has_no_action(
    monkeypatch, tmp_path, initial_log_price, daily_log_growth
):
    from src import data_loader
    from src.dashboard import gate_live_decision
    from src.decision import DecisionError
    prices = ohlcv_rule_prices((0, -2))
    close = np.exp(initial_log_price + daily_log_growth * np.arange(len(prices)))
    prices = prices.assign(open=close, high=close, low=close, close=close)
    monkeypatch.setattr(data_loader, "HISTORY_START", prices["date"].iloc[0].date().isoformat())
    now = (prices["date"].iloc[-1] + pd.DateOffset(days=1)).tz_localize("UTC")
    snapshot = data_loader.load_market_data(tmp_path / "btc.csv", downloader=lambda *_: prices, as_of=now)
    assert snapshot.decision_issue(now) is None
    with pytest.raises(DecisionError, match="Residual sigma") as exc:
        dashboard(snapshot.history)
    decision = gate_live_decision(snapshot, None, BUY_THRESHOLD, SELL_THRESHOLD, as_of=now, model_error=str(exc.value))
    assert decision.action == UNAVAILABLE and decision.event is None and decision.proposed_amount == 0
    assert "Residual sigma" in decision.reason


def test_streamlit_rollover_and_provider_outage_remove_prior_candidate(monkeypatch, tmp_path):
    import config
    import streamlit as st
    from pathlib import Path
    from streamlit.testing.v1 import AppTest
    from src import data_loader
    from src.live_portfolio import PortfolioStore

    prices = ohlcv_rule_prices((0, -2))
    now = [(prices["date"].iloc[-1] + pd.DateOffset(days=1, hours=23, minutes=59)).tz_localize("UTC")]
    real_utc_timestamp = data_loader.utc_timestamp
    monkeypatch.setattr(data_loader, "utc_timestamp", lambda value=None: real_utc_timestamp(now[0] if value is None else value))
    monkeypatch.setattr(data_loader, "HISTORY_START", prices["date"].iloc[0].date().isoformat())
    monkeypatch.setattr(config, "BACKTEST_MIN_TRAINING_OBSERVATIONS", WARMUP)
    monkeypatch.setattr(config, "BACKTEST_START_DATE", prices["date"].iloc[0].date().isoformat())
    path = tmp_path / "portfolio.sqlite3"
    monkeypatch.setattr(config, "LIVE_PORTFOLIO_PATH", path)
    PortfolioStore(path).save_portfolio(cash=2000, btc=".1", minimum_cash=500, core_btc=".01", expected_revision=None, as_of=now[0])
    cache_path = tmp_path / "btc.csv"
    real_load_market_data = data_loader.load_market_data
    fresh = real_load_market_data(cache_path, downloader=lambda *_: prices, as_of=now[0])
    snapshots = [fresh]
    calls = []
    def fetch():
        calls.append(now[0])
        return snapshots[0]
    monkeypatch.setattr(data_loader, "load_market_data", fetch)
    st.cache_data.clear()
    try:
        app = AppTest.from_file(str(Path(__file__).resolve().parents[1] / "app.py"), default_timeout=30).run()
        assert not app.exception
        assert any("BUY PROPOSAL" in item.value for item in app.warning)
        # Even if a previously cached fresh snapshot is returned on the next day,
        # publication checks the new expected close before showing a decision.
        now[0] += pd.DateOffset(minutes=2)
        app.run()
        assert len(calls) == 2
        assert not app.exception
        assert any("PORTFOLIO DECISION: UNAVAILABLE" in item.value for item in app.warning)
        assert not any("BUY PROPOSAL" in item.value for item in app.warning)
        metrics = {metric.label: metric.value for metric in app.metric}
        assert metrics["DATA STATUS"] == "BLOCKED"
        assert metrics["PROPOSED AMOUNT"] == "$0.00"
        assert metrics["RULE THRESHOLD ENTRY"] == "None"
        assert any("Historical-only valuation" in item.label for item in app.expander)
        def outage(*_):
            raise RuntimeError("provider offline")
        snapshots[0] = real_load_market_data(cache_path, downloader=outage, as_of=now[0])
        app.button[0].click().run()
        assert not app.exception
        assert any("provider offline" in item.value for item in app.warning)
        assert not any("BUY PROPOSAL" in item.value for item in app.warning)
        assert {metric.label: metric.value for metric in app.metric}["PROPOSED AMOUNT"] == "$0.00"
    finally:
        st.cache_data.clear()


def test_streamlit_manual_setup_then_confirm_actual_fill_without_duplicate(monkeypatch, tmp_path):
    import config
    import streamlit as st
    from decimal import Decimal
    from pathlib import Path
    from streamlit.testing.v1 import AppTest
    from src import data_loader
    from src.live_portfolio import PortfolioStore

    prices = ohlcv_rule_prices((0, -2))
    now = [prices["date"].iloc[-1].tz_localize("UTC") + pd.DateOffset(hours=12)]
    real_clock = data_loader.utc_timestamp
    real_loader = data_loader.load_market_data
    monkeypatch.setattr(data_loader, "utc_timestamp", lambda value=None: real_clock(now[0] if value is None else value))
    monkeypatch.setattr(data_loader, "HISTORY_START", prices["date"].iloc[0].date().isoformat())
    monkeypatch.setattr(config, "BACKTEST_MIN_TRAINING_OBSERVATIONS", WARMUP)
    monkeypatch.setattr(config, "BACKTEST_START_DATE", prices["date"].iloc[0].date().isoformat())
    path = tmp_path / "portfolio.sqlite3"
    monkeypatch.setattr(config, "LIVE_PORTFOLIO_PATH", path)
    monkeypatch.setattr(data_loader, "load_market_data", lambda: real_loader(
        tmp_path / "btc.csv", downloader=lambda *_: prices, as_of=now[0]
    ))
    st.cache_data.clear()
    try:
        app = AppTest.from_file(str(Path(__file__).resolve().parents[1] / "app.py"), default_timeout=30).run()
        assert not app.exception
        store = PortfolioStore(path)
        assert store.portfolio() is None
        assert {metric.label: metric.value for metric in app.metric}["PROPOSED AMOUNT"] == "$0.00"
        fields = {item.label: item for item in app.text_input}
        fields["Available USD cash"].set_value("2000.00")
        fields["Current BTC holdings"].set_value("0.10000000")
        fields["Minimum USD cash reserve"].set_value("500.00")
        fields["Core BTC holdings to retain"].set_value("0.01000000")
        next(item for item in app.button if item.label == "Save local portfolio").click().run()
        assert not app.exception
        assert store.portfolio().cash == Decimal("2000.00")
        assert store.records("transactions") == []
        # The next completed candle is a genuinely new entry, not a replay.
        now[0] += pd.DateOffset(days=1)
        app.run()
        assert not app.exception
        assert any("BUY PROPOSAL" in item.value for item in app.warning)
        pending = store.pending()
        assert pending is not None
        assert store.portfolio().cash == Decimal("2000.00")
        fields = {item.label: item for item in app.text_input}
        fields["Actual execution price (USD/BTC)"].set_value("50000")
        fields["Actual BTC quantity"].set_value("0.02000000")
        fields["Actual USD fee"].set_value("2.00")
        for checkbox in app.checkbox:
            if checkbox.label.startswith("I confirm") or checkbox.label.startswith("Acknowledge"):
                checkbox.set_value(True)
        next(item for item in app.button if item.label == "Record completed transaction").click().run()
        assert not app.exception
        assert store.pending() is None
        assert store.portfolio().cash == Decimal("998.00")
        assert store.portfolio().btc == Decimal("0.12000000")
        assert len(store.records("transactions")) == 1
        assert store.records("transactions")[0]["deviation_acknowledged"] == 1
        metrics = {metric.label: metric.value for metric in app.metric}
        assert metrics["PROPOSED AMOUNT"] == "$0.00"
        assert metrics["AUDIT STATUS"] == "CONFIRMED"
        assert not any("BUY PROPOSAL" in item.value for item in app.warning)
        # Change simulation assumptions without reconciling actual portfolio or ledger.
        actual_state = store.portfolio()
        actual_transactions = store.records("transactions")
        controls = {item.label: item for item in app.number_input}
        controls["Simulation starting cash (USD)"].set_value(3000.0)
        controls["Simulation starting BTC"].set_value(0.1)
        controls["Trading fee (bps per fill)"].set_value(25.0)
        controls["Simulation minimum cash (USD)"].set_value(1000.0)
        controls["Recurring cash contribution (USD)"].set_value(100.0)
        app.run()
        assert not app.exception
        assert store.portfolio() == actual_state and store.records("transactions") == actual_transactions
        metrics = {metric.label: metric.value for metric in app.metric}
        assert metrics["STARTING CAPITAL"] != "$1,000.00"
        assert metrics["AVAILABLE CASH (LOCAL)"] == "$998.00"
        assert "FLOW-ADJUSTED RETURN" in metrics
    finally:
        st.cache_data.clear()
