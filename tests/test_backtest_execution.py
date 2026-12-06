"""Phase 9: cost-aware fills, matched funding and reproducible return metrics."""

from __future__ import annotations

from dataclasses import replace
import json

import numpy as np
import pandas as pd
import pytest

from src.backtest import BacktestConfig, BacktestError, run_backtest
from src.backtest_execution import add_funded_benchmarks, flow_adjusted_performance, simulate_funded_replay
from src.signals import BUY, SELL
from tests.test_dashboard import rule_prices, WARMUP


def config(**changes):
    return replace(BacktestConfig("2024-01-30", 2000, 0, -1.5, 2.0, 1000, 500, 3), **changes)


def fixture_days(start="2024-01-30", periods=4, prices=None):
    close = prices if prices is not None else [100] * periods
    return pd.DataFrame({"date": pd.date_range(start, periods=periods, freq="D"), "open": close, "close": close, "model_available": True})


def entries(days, selected):
    return pd.DataFrame(
        [{"date": days.loc[i, "date"], "close": days.loc[i, "close"], "trend_price": 100,
          "z_score": -2 if action == BUY else 2.5, "signal": action} for i, action in selected],
        columns=["date", "close", "trend_price", "z_score", "signal"],
    )


def test_exact_gross_buy_with_spread_slippage_fee_and_mark_to_market():
    days = fixture_days()
    cfg = config(fee_bps=50, spread_bps=200, slippage_bps=100)
    simulation, daily, unfilled, outcome = simulate_funded_replay(days, entries(days, [(1, BUY)]), cfg)
    trade = simulation.ledger.iloc[0]
    assert trade["signal_date"] == pd.Timestamp("2024-01-31")
    assert trade["date"] == pd.Timestamp("2024-02-01")
    assert trade["opening_price"] == 100
    assert trade["btc_price"] == 102
    assert trade["dollar_amount"] == 1000
    assert trade["btc_quantity"] == pytest.approx(1000 / 102)
    assert trade["fee_usd"] == 5
    assert trade["cash_after"] == 995
    assert trade["net_cash_change"] == -1005
    assert trade["spread_cost_usd"] == pytest.approx(1000 / 102)
    assert trade["slippage_cost_usd"] == pytest.approx(1000 / 102)
    assert trade["total_portfolio_value"] == pytest.approx(2000 - trade["execution_cost_usd"])
    assert daily.iloc[-1]["total_portfolio_value"] == pytest.approx(trade["total_portfolio_value"])
    assert simulation.skipped_events.empty and unfilled.empty


def test_sell_price_is_adverse_and_gross_proceeds_exclude_fee():
    days = fixture_days()
    cfg = config(starting_cash=1000, starting_btc=10, fee_bps=100, spread_bps=200, slippage_bps=100)
    simulation, daily, _, _ = simulate_funded_replay(days, entries(days, [(1, SELL)]), cfg)
    trade = simulation.ledger.iloc[0]
    assert trade["btc_price"] == 98
    assert trade["btc_quantity"] == pytest.approx(500 / 98)
    assert trade["fee_usd"] == 5
    assert trade["net_cash_change"] == 495
    assert simulation.state.cash == 1495
    assert simulation.state.btc_quantity == pytest.approx(10 - 500 / 98)
    assert daily.iloc[-1]["total_portfolio_value"] == pytest.approx(2000 - trade["execution_cost_usd"])


@pytest.mark.parametrize("cfg,action,reason", [
    (config(starting_cash=1500, minimum_cash=500, fee_bps=50), BUY, "Minimum cash reserve"),
    (config(starting_cash=1000, fee_bps=50), BUY, "Insufficient cash"),
    (config(starting_cash=100, starting_btc=10, core_btc=5, slippage_bps=100), SELL, "Core BTC holdings"),
])
def test_signal_pass_can_fail_at_actual_open_without_charging_costs(cfg, action, reason):
    days = fixture_days()
    simulation, daily, _, outcome = simulate_funded_replay(days, entries(days, [(1, action)]), cfg)
    assert len(simulation.ledger) == 0
    skipped = simulation.skipped_events.iloc[0]
    assert skipped["stage"] == "next_open" and reason in skipped["reason"]
    assert outcome[pd.Timestamp("2024-01-31")] == "blocked_at_fill"
    assert simulation.state.cash == cfg.starting_cash
    assert simulation.state.btc_quantity == cfg.starting_btc


def test_next_day_deposit_does_not_revive_unaffordable_close_signal():
    days = fixture_days()
    cfg = config(starting_cash=500, contribution_amount=1000)
    simulation, daily, _, outcome = simulate_funded_replay(days, entries(days, [(1, BUY)]), cfg)
    assert simulation.ledger.empty
    assert simulation.skipped_events.iloc[0]["stage"] == "signal_close"
    assert outcome[pd.Timestamp("2024-01-31")] == "blocked_at_signal"
    assert daily.loc[daily.date == pd.Timestamp("2024-02-01"), "external_contribution"].iloc[0] == 1000
    assert simulation.state.cash == 1500


def test_scheduled_contribution_arrives_before_an_eligible_open_fill():
    days = fixture_days()
    cfg = config(starting_cash=1000, fee_bps=100, contribution_amount=100)
    simulation, daily, _, _ = simulate_funded_replay(days, entries(days, [(1, BUY)]), cfg)
    assert simulation.ledger.iloc[0]["cash_before"] == 1100
    assert simulation.state.cash == 90
    assert simulation.ledger.iloc[0]["fee_usd"] == 10


def test_monthly_and_weekly_deposits_exclude_initial_actionable_day():
    for frequency, start, periods, expected in [
        ("monthly", "2024-02-01", 32, ["2024-03-01"]),
        ("weekly", "2024-02-05", 15, ["2024-02-12", "2024-02-19"]),
    ]:
        days = fixture_days(start, periods)
        _, daily, _, _ = simulate_funded_replay(days, entries(days, []), config(contribution_amount=25, contribution_frequency=frequency))
        actual = daily.loc[daily.external_contribution > 0, "date"].dt.strftime("%Y-%m-%d").tolist()
        assert actual == expected


def test_flat_market_deposits_are_not_returns_or_drawdown():
    days = fixture_days()
    cfg = config(starting_cash=1000, starting_btc=2, contribution_amount=100)
    simulation, daily, _, _ = simulate_funded_replay(days, entries(days, []), cfg)
    benchmarked, initial = add_funded_benchmarks(daily, cfg)
    assert initial == 1200
    assert benchmarked["funded_capital"].iloc[-1] == 1300
    assert benchmarked["passive_value"].iloc[-1] == 1300
    assert benchmarked["buy_and_hold_value"].iloc[-1] == 1300
    assert benchmarked["total_portfolio_value"].iloc[-1] == 1300
    for value_col, pre_col in [
        ("total_portfolio_value", "pre_contribution_value"),
        ("buy_and_hold_value", "buy_and_hold_pre_contribution_value"),
        ("passive_value", "passive_pre_contribution_value"),
    ]:
        metrics, index = flow_adjusted_performance(benchmarked[value_col], benchmarked[pre_col], benchmarked["external_contribution"], initial)
        assert metrics["total_return"] == pytest.approx(0)
        assert metrics["maximum_drawdown"] == pytest.approx(0)
        assert np.allclose(index, 1)


def test_time_weighted_return_splits_at_pre_deposit_open():
    metrics, index = flow_adjusted_performance([100, 300], [100, 200], [0, 100], 100)
    assert metrics["total_return"] == pytest.approx(1.0)
    assert index.tolist() == pytest.approx([1, 2])
    metrics, index = flow_adjusted_performance([100, 150], [100, 200], [0, 100], 100)
    assert metrics["total_return"] == pytest.approx(0)


def test_full_btc_benchmark_invests_identical_budget_including_costs():
    days = fixture_days()
    cfg = config(starting_cash=1000, starting_btc=2, contribution_amount=100, fee_bps=100, spread_bps=200, slippage_bps=100)
    _, daily, _, _ = simulate_funded_replay(days, entries(days, []), cfg)
    benchmarked, initial = add_funded_benchmarks(daily, cfg)
    expected_qty = 2 + (1000 + 100) / 1.01 / 102
    assert initial == 1200
    assert benchmarked["buy_and_hold_btc_quantity"].iloc[-1] == pytest.approx(expected_qty)
    assert benchmarked["passive_value"].iloc[-1] == 1300
    assert benchmarked["buy_and_hold_fee_usd"].sum() == pytest.approx(1100 * .01 / 1.01)
    metrics, _ = flow_adjusted_performance(benchmarked["buy_and_hold_value"], benchmarked["buy_and_hold_pre_contribution_value"], benchmarked["external_contribution"], initial)
    assert metrics["total_return"] < 0 and metrics["maximum_drawdown"] < 0


def test_cutoff_audit_only_unfilled_if_close_eligible():
    days = fixture_days()
    _, _, unfilled, outcome = simulate_funded_replay(days, entries(days, [(3, BUY)]), config())
    assert len(unfilled) == 1 and outcome[days.date.iloc[-1]] == "unfilled_at_cutoff"
    simulation, _, unfilled, outcome = simulate_funded_replay(days, entries(days, [(3, BUY)]), config(starting_cash=500))
    assert unfilled.empty and len(simulation.skipped_events) == 1
    assert outcome[days.date.iloc[-1]] == "blocked_at_signal"


def test_full_replay_summary_reconciles_and_cutoff_metadata_reproducible():
    prices = rule_prices()
    first = prices.date.iloc[WARMUP].date().isoformat()
    end = prices.date.iloc[-1].date().isoformat()
    cfg = config(starting_date=first, ending_date=end, min_training_observations=WARMUP,
                 starting_cash=5000, starting_btc=.05, minimum_cash=1000, core_btc=.01,
                 fee_bps=25, spread_bps=20, slippage_bps=10, contribution_amount=100, contribution_frequency="weekly")
    r = run_backtest(prices, cfg)
    s = r.summary
    ledger = r.simulation.ledger
    assert s["actionable_events"] == s["executed_events"] + s["skipped_events"] + s["unexecuted_signals"]
    assert s["ending_cash"] == pytest.approx(cfg.starting_cash + s["total_contributions"] + ledger["net_cash_change"].sum())
    assert s["net_btc_accumulated"] == pytest.approx(s["btc_purchased"] - s["btc_sold"])
    assert s["ending_portfolio_value"] == pytest.approx(s["ending_cash"] + s["ending_btc_holdings"] * r.daily_values.close.iloc[-1])
    assert s["total_execution_cost_usd"] == pytest.approx(s["total_fees_usd"] + s["total_spread_cost_usd"] + s["total_slippage_cost_usd"])
    assert s["net_gain_usd"] == pytest.approx(s["ending_portfolio_value"] - s["initial_capital"] - s["total_contributions"])
    assert s["metadata"]["data_cutoff"] == end
    assert s["metadata"]["settings"]["core_btc"] == cfg.core_btc
    assert len(s["metadata"]["input_data_sha256"]) == 64
    assert json.dumps(s, allow_nan=False)
    again = run_backtest(prices, cfg)
    assert s == again.summary
    assert (r.daily_values["cash"] >= 0).all() and (r.daily_values["btc_quantity"] >= 0).all()
    early = run_backtest(prices, replace(cfg, ending_date=prices.date.iloc[-2].date().isoformat()))
    assert early.summary["ending_date"] == prices.date.iloc[-2].date().isoformat()


@pytest.mark.parametrize("changes", [
    {"fee_bps": -1}, {"spread_bps": 18000, "slippage_bps": 1000}, {"fee_bps": 10000},
    {"contribution_amount": -1}, {"contribution_frequency": "daily"}, {"starting_cash": 0, "starting_btc": 0},
    {"minimum_cash": float("inf")}, {"starting_date": "2017-01-10", "ending_date": "2017-01-08"},
])
def test_invalid_config_fails_clearly(changes):
    cfg = config(starting_date="2017-01-06", min_training_observations=WARMUP)
    with pytest.raises(BacktestError):
        run_backtest(rule_prices(), replace(cfg, **changes))
