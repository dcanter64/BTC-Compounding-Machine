"""Run the predeclared Phase 10 retrospective, chronological validation matrix.

Uses only the fixed completed historical file identified by the matrix hash.
No provider requests, live portfolio reads/writes, or threshold optimization.
"""

from __future__ import annotations

import argparse
from dataclasses import replace
import hashlib
from importlib.metadata import version
import json
from pathlib import Path
import platform

import numpy as np
import pandas as pd

from config import CACHE_PATH, PROJECT_ROOT
from src.backtest import BacktestConfig, run_backtest
from src.decision import prepare_price_data
from src.signals import BUY, SELL, HOLD

MATRIX_PATH = PROJECT_ROOT / "validation" / "phase10_matrix.json"
DEFAULT_OUTPUT = PROJECT_ROOT / "output" / "phase10_validation"


def write_json(path: Path, value) -> None:
    path.write_text(json.dumps(value, indent=2, allow_nan=False), encoding="utf-8")


def scenario_matrix(data, matrix):
    """Expand only the frozen matrix; fix settings before each holdout."""
    base = matrix["base_settings"]
    windows = matrix["chronological_windows"]
    allocations = matrix["starting_btc_value_fractions"]
    costs = matrix["cost_cases"]
    scenarios = []

    def add(category, window, allocation, cost_case, *, suffix="", anchor=None, **changes):
        start, end = window["start"], window["end"]
        first = float(data.loc[data["date"] == pd.Timestamp(start), "close"].iloc[0])
        fraction = allocations[allocation]
        capital = base["initial_capital"]
        btc = capital * fraction / first
        settings = BacktestConfig(
            starting_date=start, ending_date=end, starting_cash=capital * (1 - fraction),
            starting_btc=btc, buy_threshold=base["buy_threshold"], sell_threshold=base["sell_threshold"],
            buy_amount=base["buy_amount"], sell_amount=base["sell_amount"],
            min_training_observations=base["min_training_observations"], **costs[cost_case],
        )
        if "core_fraction_of_starting_btc" in changes:
            changes["core_btc"] = btc * changes.pop("core_fraction_of_starting_btc")
        settings = replace(settings, **changes)
        name = f"{category}_{window['id']}_{allocation}_{cost_case}" + (f"_{suffix}" if suffix else "")
        scenarios.append((name, category, window["id"], allocation, cost_case, anchor or matrix["history_start"], settings))

    for window in windows:
        for allocation in allocations:
            for cost in costs:
                add("primary", window, allocation, cost)
    if funding := matrix.get("funding_sensitivity"):
        for window in windows:
            add("funding", window, funding["allocation"], funding["cost_case"],
                contribution_amount=funding["contribution_amount"], contribution_frequency=funding["contribution_frequency"],
                minimum_cash=funding["minimum_cash"], core_fraction_of_starting_btc=funding["core_fraction_of_starting_btc"])
    if sensitivity := matrix.get("threshold_sensitivity"):
        for window in windows:
            for name, (buy, sell) in sensitivity["pairs"].items():
                add("threshold", window, sensitivity["allocation"], sensitivity["cost_case"],
                    suffix=name, buy_threshold=buy, sell_threshold=sell)
    if sensitivity := matrix.get("common_end_sensitivity"):
        for start in sensitivity["starts"]:
            add("common_end", {"id": f"{start[:4]}_{sensitivity['end'][:4]}", "start": start, "end": sensitivity["end"]},
                sensitivity["allocation"], sensitivity["cost_case"])
    if sensitivity := matrix.get("history_anchor_sensitivity"):
        for window in windows:
            if window["id"] in sensitivity["windows"]:
                for anchor in sensitivity["starts"]:
                    add("anchor", window, sensitivity["allocation"], sensitivity["cost_case"],
                        suffix=anchor[:4], anchor=anchor)
    return scenarios


def longest_run(history, zone):
    matching = history["signal"] == zone
    runs = matching.groupby((matching != matching.shift()).cumsum()).sum()
    return int(runs.max()) if len(runs) else 0


def data_revision_check(fixed, cutoff):
    """Compare with current local cache if present; never substitute other data."""
    result = {"cache_checked": False, "note": "Provider point-in-time archives are unavailable."}
    if not CACHE_PATH.exists():
        return result
    try:
        other = pd.read_csv(CACHE_PATH)
        other["date"] = pd.to_datetime(other["date"], errors="raise")
        other = other.loc[other["date"] <= pd.Timestamp(cutoff)]
        other = prepare_price_data(other, as_of=pd.Timestamp(cutoff) + pd.DateOffset(days=1))
        columns = [column for column in ("open", "high", "low", "close", "volume")
                   if column in fixed.columns and column in other.columns]
        joined = fixed[["date", *columns]].merge(other[["date", *columns]], on="date", suffixes=("_fixed", "_cache"))
        exact = np.zeros(len(joined), dtype=bool)
        material = np.zeros(len(joined), dtype=bool)
        for col in columns:
            a, b = joined[f"{col}_fixed"].to_numpy(float), joined[f"{col}_cache"].to_numpy(float)
            exact |= a != b
            material |= ~np.isclose(a, b, rtol=1e-8, atol=1e-8)
        result.update({
            "cache_checked": True, "cache_file_sha256": hashlib.sha256(CACHE_PATH.read_bytes()).hexdigest(),
            "overlap_days": len(joined), "exact_difference_days": int(exact.sum()),
            "material_difference_days_rtol_atol_1e_8": int(material.sum()),
            "note": "Comparison detects local snapshot differences only; it cannot establish point-in-time provider revisions or data correctness.",
        })
    except Exception as exc:
        result["note"] = f"Local cache comparison unavailable: {exc}"
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--price-file", type=Path, default=None)
    parser.add_argument("--matrix", type=Path, default=MATRIX_PATH)
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT)
    args = parser.parse_args()
    matrix = json.loads(args.matrix.read_text(encoding="utf-8"))
    source = args.price_file or PROJECT_ROOT / matrix["fixed_price_file"]
    raw_hash = hashlib.sha256(source.read_bytes()).hexdigest()
    if raw_hash != matrix["sha256"]:
        raise ValueError("Historical file differs from the predeclared snapshot hash; do not silently change the holdout inputs.")
    as_of = pd.Timestamp(matrix["data_cutoff"]) + pd.DateOffset(days=1)
    data = prepare_price_data(pd.read_csv(source), as_of=as_of)
    if data["date"].iloc[-1] != pd.Timestamp(matrix["data_cutoff"]):
        raise ValueError("Fixed data cutoff differs from the validation matrix.")
    args.output_dir.mkdir(parents=True, exist_ok=True)
    root = args.output_dir
    cases = scenario_matrix(data, matrix)
    write_json(root / "provenance.json", {
        "matrix_sha256": hashlib.sha256(args.matrix.read_bytes()).hexdigest(),
        "input_file_sha256": raw_hash, "data_cutoff": matrix["data_cutoff"],
        "row_count": len(data), "planned_cases": len(cases),
        "python": platform.python_version(),
        "packages": {name: version(name) for name in ("numpy", "pandas", "matplotlib", "streamlit", "yfinance")},
        "local_cache_comparison": data_revision_check(data, matrix["data_cutoff"]),
        "chronological_holdout_caveat": matrix["limitations"],
    })
    metrics, skip_rows, anchor_rows = [], [], []
    baseline_signals = {}
    for i, (name, category, window, allocation, cost, anchor, cfg) in enumerate(cases, 1):
        selected = data.loc[data["date"] >= pd.Timestamp(anchor)].reset_index(drop=True)
        result = run_backtest(selected, cfg, as_of=as_of)
        s, h, daily = result.summary, result.signal_history, result.daily_values
        ledger = result.simulation.ledger
        if s["actionable_events"] != s["executed_events"] + s["skipped_events"] + s["unexecuted_signals"]:
            raise AssertionError(f"Unreconciled event count: {name}")
        if not np.isclose(s["ending_cash"], cfg.starting_cash + s["total_contributions"] + ledger["net_cash_change"].sum(), atol=1e-7):
            raise AssertionError(f"Unreconciled cash: {name}")
        if not np.isclose(s["ending_btc_holdings"], cfg.starting_btc + s["btc_purchased"] - s["btc_sold"], atol=1e-9):
            raise AssertionError(f"Unreconciled BTC: {name}")
        if (daily["cash"] < 0).any() or (daily["btc_quantity"] < 0).any():
            raise AssertionError(f"Negative balance: {name}")
        folder = root / name
        folder.mkdir(exist_ok=True)
        write_json(folder / "backtest_summary.json", s)
        result.simulation.ledger.to_csv(folder / "executed.csv", index=False)
        result.simulation.skipped_events.to_csv(folder / "skipped.csv", index=False)
        result.unexecuted_signal_events.to_csv(folder / "unfilled.csv", index=False)
        result.signal_events.to_csv(folder / "rule_events.csv", index=False)
        if category == "primary" and allocation == "mixed" and cost == "illustrative":
            daily.to_csv(folder / "daily_values.csv", index=False)
            baseline_signals[window] = (h[["date", "signal"]], result.signal_events[["date", "signal"]])
        if category == "anchor":
            original_history, original_events = baseline_signals[window]
            joined = h[["date", "signal"]].merge(original_history, on="date", suffixes=("_alternative", "_original"))
            shared = result.signal_events[["date", "signal"]].merge(original_events, on=["date", "signal"])
            anchor_rows.append({"scenario": name, "history_start": anchor, "window": window,
                "common_days": len(joined), "different_zone_days": int((joined.signal_alternative != joined.signal_original).sum()),
                "different_zone_fraction": float((joined.signal_alternative != joined.signal_original).mean()),
                "original_events": len(original_events), "alternative_events": len(result.signal_events),
                "matching_event_date_and_side": len(shared)})
        retained_keys = [
            "starting_date", "ending_date", "initial_capital", "starting_btc", "total_contributions",
            "ending_portfolio_value", "net_gain_usd", "total_return", "maximum_drawdown",
            "ending_btc_holdings", "net_btc_accumulated", "btc_purchased", "btc_sold",
            "net_cash_from_trimming", "average_cash_exposure", "no_trade_fraction", "no_entry_fraction",
            "actionable_events", "funding_eligible_events", "executed_events", "skipped_events",
            "signal_blocked_events", "fill_blocked_events", "unexecuted_signals", "execution_fraction",
            "total_execution_cost_usd", "benchmark_ending_value", "benchmark_total_return", "benchmark_maximum_drawdown",
            "benchmark_ending_btc", "passive_ending_value", "passive_total_return", "passive_maximum_drawdown",
            "passive_ending_btc",
        ]
        counts = h["signal"].value_counts()
        row = {"scenario": name, "category": category, "window": window, "allocation": allocation,
               "cost_case": cost, "history_anchor": anchor, "BUY_threshold": cfg.buy_threshold,
               "SELL_threshold": cfg.sell_threshold, **{key: s[key] for key in retained_keys},
               "days": len(h), "buy_zone_days": int(counts.get(BUY, 0)), "sell_zone_days": int(counts.get(SELL, 0)),
               "hold_zone_days": int(counts.get(HOLD, 0)), "longest_buy_zone_days": longest_run(h, BUY),
               "longest_sell_zone_days": longest_run(h, SELL),
               "btc_market_return": float(daily.close.iloc[-1] / daily.close.iloc[0] - 1),
               "btc_market_drawdown": float((daily.close / daily.close.cummax() - 1).min()),
               "return_minus_full_btc": s["total_return"] - s["benchmark_total_return"],
               "return_minus_passive": s["total_return"] - s["passive_total_return"],
               "gain_vs_full_btc_usd": s["ending_portfolio_value"] - s["benchmark_ending_value"],
               "gain_vs_passive_usd": s["ending_portfolio_value"] - s["passive_ending_value"]}
        metrics.append(row)
        for reason, count in s["skipped_reasons"].items():
            skip_rows.append({"scenario": name, "reason": reason, "count": count})
        print(f"[{i}/{len(cases)}] {name}: TWR={s['total_return']:.2%}; executed={s['executed_events']}; skipped={s['skipped_events']}", flush=True)

    pd.DataFrame(metrics).to_csv(root / "scenario_results.csv", index=False)
    pd.DataFrame(skip_rows, columns=["scenario", "reason", "count"]).to_csv(root / "skip_reasons.csv", index=False)
    if anchor_rows:
        pd.DataFrame(anchor_rows).to_csv(root / "history_anchor_sensitivity.csv", index=False)
    print(f"Completed {len(metrics)} predeclared scenarios. Reports: {root}", flush=True)


if __name__ == "__main__":
    main()
