"""Release contracts linking validated data, dashboard audit and historical fills."""

from __future__ import annotations

from decimal import Decimal
import json

import pandas as pd
import pytest

from run_phase10_validation import MATRIX_PATH, scenario_matrix
from src import data_loader
from src.backtest import BacktestConfig, run_backtest
from src.dashboard import build_current_dashboard_state, gate_live_decision
from src.decision import UNAVAILABLE
from src.live_portfolio import PortfolioStore
from tests.test_dashboard import rule_prices, WARMUP


def complete_fixture():
    prices = rule_prices()
    prices["open"] = 50000.0
    # A low next-day opening price may make an otherwise eligible SELL
    # unaffordable. All modeled gross quantities at the open are exact sats.
    prices.loc[WARMUP + 6, "open"] = 10000.0
    prices["high"] = prices[["open", "close"]].max(axis=1) * 1.01
    prices["low"] = prices[["open", "close"]].min(axis=1) * 0.99
    prices["volume"] = 1000.0
    return prices


@pytest.mark.parametrize("cash,btc,reserve,core", [(3500, ".05", 500, ".02"), (1000, ".02", 0, ".005")])
def test_chronological_live_and_replay_agree_on_every_candle_and_actual_fill(tmp_path, monkeypatch, cash, btc, reserve, core):
    prices = complete_fixture()
    first = prices.date.iloc[WARMUP]
    cfg = BacktestConfig(first, cash, float(btc), -1.5, 2.0, 1000, 500, WARMUP,
                         minimum_cash=reserve, core_btc=float(core))
    result = run_backtest(prices, cfg)
    monkeypatch.setattr(data_loader, "HISTORY_START", prices.date.iloc[0].date().isoformat())
    path = tmp_path / "portfolio.sqlite3"
    store = PortfolioStore(path)
    initial_time = first.tz_localize("UTC")
    store.save_portfolio(cash=cash, btc=btc, minimum_cash=reserve, core_btc=core,
                         expected_revision=None, as_of=initial_time)
    expected = {}
    for row in result.simulation.ledger.to_dict("records"):
        expected[pd.Timestamp(row["signal_date"])] = "executed"
    for row in result.simulation.skipped_events.to_dict("records"):
        expected[pd.Timestamp(row["signal_date"])] = "blocked_at_signal" if row["stage"] == "signal_close" else "blocked_at_fill"
    for row in result.unexecuted_signal_events.to_dict("records"):
        expected[pd.Timestamp(row["date"])] = "unfilled_at_cutoff"
    fills = result.simulation.ledger.set_index("date")
    blocked_fills = result.simulation.skipped_events.loc[result.simulation.skipped_events["stage"] == "next_open"]
    signal_history = result.signal_history.set_index("date")
    daily = result.daily_values.set_index("date")

    for i in range(WARMUP, len(prices)):
        date = prices.date.iloc[i]
        now = (date + pd.DateOffset(days=1, hours=1)).tz_localize("UTC")
        # Reopen on each iteration to verify durable state and idempotence.
        store = PortfolioStore(path)
        pending = store.pending()
        if pending:
            if date in fills.index:
                fill = fills.loc[date]
                gross = Decimal(str(fill["dollar_amount"]))
                quantity = gross / Decimal(str(fill["btc_price"]))
                store.confirm(pending["id"], execution_date=date.date(), price=fill["btc_price"],
                              quantity=quantity, fee=0, acknowledge_deviation=True, as_of=now)
            else:
                assert date in blocked_fills["date"].tolist()
                store.decline(pending["id"], as_of=now)
        else:
            assert date not in fills.index

        # Deliberately observe a provider outage before a valid new candle;
        # it cannot create an action or consume the valid candle's opportunity.
        if i == WARMUP + 1:
            def offline(*_):
                raise RuntimeError("fixture provider offline")
            stale = data_loader.load_market_data(tmp_path / "historical_cache.csv", downloader=offline, as_of=now)
            unavailable = gate_live_decision(stale, None, cfg.buy_threshold, cfg.sell_threshold, as_of=now)
            blocked = store.evaluate(unavailable, buy_amount=cfg.buy_amount, sell_amount=cfg.sell_amount,
                                     min_training_observations=WARMUP, as_of=now)
            assert blocked.action == UNAVAILABLE and blocked.amount == 0

        prefix = prices.iloc[:i+1].copy()
        snapshot = data_loader.load_market_data(tmp_path / "historical_cache.csv", downloader=lambda *_: prefix, as_of=now)
        state = build_current_dashboard_state(snapshot.history, cfg.buy_threshold, cfg.sell_threshold,
                                             cfg.buy_amount, cfg.sell_amount, min_training_observations=WARMUP, as_of=now)
        rule = gate_live_decision(snapshot, state.decision, cfg.buy_threshold, cfg.sell_threshold, as_of=now)
        assert rule.zone == signal_history.loc[date, "signal"]
        should_be_event = date in expected
        assert (rule.event is not None) == should_be_event
        before = store.portfolio()
        proposal = store.evaluate(rule, buy_amount=cfg.buy_amount, sell_amount=cfg.sell_amount,
                                  min_training_observations=WARMUP, as_of=now)
        if should_be_event and expected[date] != "blocked_at_signal":
            assert proposal.action == rule.event and proposal.amount > 0 and proposal.status == "pending"
        else:
            assert proposal.action == "HOLD" and proposal.amount == 0
        duplicate = store.evaluate(rule, buy_amount=cfg.buy_amount, sell_amount=cfg.sell_amount,
                                   min_training_observations=WARMUP, as_of=now)
        assert duplicate.amount == 0 and duplicate.record_id == proposal.record_id
        assert store.portfolio() == before  # proposals themselves never mutate balances
        assert float(before.cash) == pytest.approx(daily.loc[date, "cash"], abs=1e-8)
        assert float(before.btc) == pytest.approx(daily.loc[date, "btc_quantity"], abs=1e-8)

    assert len(store.records("transactions")) == len(result.simulation.ledger)
    assert len([r for r in store.records("decisions") if r["event_key"].startswith("BTC-USD:")]) == len(result.signal_history)
    if cash == 1000:
        assert result.summary["signal_blocked_events"] > 0 and result.summary["fill_blocked_events"] > 0
    assert float(store.portfolio().cash) == pytest.approx(result.summary["ending_cash"])
    assert float(store.portfolio().btc) == pytest.approx(result.summary["ending_btc_holdings"])


@pytest.mark.parametrize("side,eligible_offset", [("BUY", 1), ("SELL", 5)])
def test_inclusive_exact_boundary_dashboard_and_replay_event_agreement(side, eligible_offset):
    data = complete_fixture()
    date = data.date.iloc[WARMUP + eligible_offset]
    prefix = data.loc[data.date <= date]
    before = build_current_dashboard_state(prefix, -1.5, 2.0, min_training_observations=WARMUP)
    boundary = before.decision.z_score
    buy, sell = (boundary, 2.0) if side == "BUY" else (-1.5, boundary)
    state = build_current_dashboard_state(prefix, buy, sell, min_training_observations=WARMUP)
    cfg = BacktestConfig(data.date.iloc[WARMUP], 10000, .1, buy, sell, 1000, 500,
                         WARMUP, ending_date=date)
    replay = run_backtest(data, cfg)
    assert state.decision.z_score == boundary
    assert state.decision.zone == side and state.decision.event == side
    assert replay.signal_events.iloc[-1]["date"] == date
    assert replay.signal_events.iloc[-1]["signal"] == side


def test_frozen_validation_matrix_is_complete_and_not_outcome_selected():
    matrix = json.loads(MATRIX_PATH.read_text(encoding="utf-8"))
    dates = sorted(set([w["start"] for w in matrix["chronological_windows"]] + matrix["common_end_sensitivity"]["starts"]))
    fixture = pd.DataFrame({"date": pd.to_datetime(dates), "close": [50000] * len(dates)})
    cases = scenario_matrix(fixture, matrix)
    assert len(cases) == len({case[0] for case in cases}) == 33
    assert sum(case[1] == "primary" for case in cases) == 18
    for _, category, _, _, _, _, config in cases:
        assert config.buy_threshold < config.sell_threshold
        assert config.starting_cash + config.starting_btc * 50000 == pytest.approx(10000)
        if category != "threshold":
            assert (config.buy_threshold, config.sell_threshold) == (-1.5, 2.0)


def test_supplemental_decline_matrix_preserves_rules_and_equal_capital():
    matrix = json.loads(MATRIX_PATH.with_name("phase10_stress_matrix.json").read_text(encoding="utf-8"))
    fixture = pd.DataFrame({"date": pd.to_datetime(["2018-01-01", "2022-01-01"]), "close": [50000, 40000]})
    cases = scenario_matrix(fixture, matrix)
    assert len(cases) == len({case[0] for case in cases}) == 6
    for _, category, _, _, cost, _, cfg in cases:
        assert category == "primary" and cost == "illustrative"
        assert (cfg.buy_threshold, cfg.sell_threshold, cfg.buy_amount, cfg.sell_amount) == (-1.5, 2.0, 1000, 500)
        assert cfg.contribution_amount == 0


def test_cli_fixed_snapshot_reports_reproduce_summary(monkeypatch, tmp_path):
    import run_phase4
    import sys
    prices = complete_fixture()
    source = tmp_path / "prices.csv"
    prices.to_csv(source, index=False)
    output = tmp_path / "reports"
    args = ["run_phase4.py", "--price-file", str(source), "--output-dir", str(output),
            "--starting-date", str(prices.date.iloc[WARMUP].date()),
            "--ending-date", str(prices.date.iloc[-1].date()), "--min-training-observations", str(WARMUP),
            "--starting-cash", "3000", "--fee-bps", "25", "--spread-bps", "20", "--slippage-bps", "10"]
    monkeypatch.setattr(sys, "argv", args)
    monkeypatch.setattr(run_phase4, "load_btc_data", lambda: pytest.fail("fixed input must not fetch provider"))
    run_phase4.main()
    first = json.loads((output / "backtest_summary.json").read_text())
    run_phase4.main()
    second = json.loads((output / "backtest_summary.json").read_text())
    assert first == second
    assert first["metadata"]["settings"]["fee_bps"] == 25
    assert first["metadata"]["data_cutoff"] == str(prices.date.iloc[-1].date())
    for name in ["backtest_ledger.csv", "backtest_skipped_events.csv", "backtest_daily_values.csv", "backtest_performance.png"]:
        assert (output / name).stat().st_size > 0
