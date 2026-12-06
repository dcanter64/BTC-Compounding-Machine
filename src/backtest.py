"""Historically actionable expanding-window backtest calculations."""

from __future__ import annotations

from dataclasses import asdict, dataclass
import hashlib
import math

import numpy as np
import pandas as pd

from src.portfolio import PortfolioSimulation
from src.backtest_execution import simulate_funded_replay, add_funded_benchmarks, flow_adjusted_performance
from src.decision import (
    DecisionError, MODEL_VERSION, build_authoritative_signals,
    calculate_expanding_log_trend as _calculate_expanding_log_trend,
    prepare_price_data,
)
from src.signals import validate_thresholds


class BacktestError(ValueError):
    """Raised when a backtest cannot be calculated safely or fairly."""


@dataclass(frozen=True)
class BacktestConfig:
    """All user-configurable inputs for one transparent historical replay."""

    starting_date: str | pd.Timestamp
    starting_cash: float
    starting_btc: float
    buy_threshold: float
    sell_threshold: float
    buy_amount: float
    sell_amount: float
    min_training_observations: int = 730
    ending_date: str | pd.Timestamp | None = None
    minimum_cash: float = 0.0
    core_btc: float = 0.0
    fee_bps: float = 0.0
    spread_bps: float = 0.0
    slippage_bps: float = 0.0
    contribution_amount: float = 0.0
    contribution_frequency: str = "monthly"


@dataclass(frozen=True)
class BacktestResult:
    """Model, signals, ledger, daily valuations, and summary from one replay."""

    expanding_trend_data: pd.DataFrame
    signal_history: pd.DataFrame
    signal_events: pd.DataFrame
    execution_events: pd.DataFrame
    unexecuted_signal_events: pd.DataFrame
    simulation: PortfolioSimulation
    daily_values: pd.DataFrame
    summary: dict[str, object]


def _prepare_price_data(price_data: pd.DataFrame, *, as_of=None) -> pd.DataFrame:
    try:
        return prepare_price_data(price_data, as_of=as_of)
    except DecisionError as exc:
        raise BacktestError(str(exc)) from exc


def _validate_backtest_config(config: BacktestConfig, price_data: pd.DataFrame) -> pd.Timestamp:
    try:
        starting_date = pd.Timestamp(config.starting_date).normalize()
    except (TypeError, ValueError) as exc:
        raise BacktestError("Starting date is invalid.") from exc
    if pd.isna(starting_date) or starting_date.tz is not None or starting_date < price_data["date"].min() or starting_date > price_data["date"].max():
        raise BacktestError("Starting date must fall within the supplied price history.")
    validate_thresholds(config.buy_threshold, config.sell_threshold)
    for value, name in (
        (config.starting_cash, "Starting cash"),
        (config.starting_btc, "Starting BTC"),
        (config.minimum_cash, "Minimum cash reserve"),
        (config.core_btc, "Core BTC"),
        (config.fee_bps, "Fee bps"),
        (config.spread_bps, "Spread bps"),
        (config.slippage_bps, "Slippage bps"),
        (config.contribution_amount, "Contribution amount"),
        (config.buy_amount, "BUY amount"),
        (config.sell_amount, "SELL amount"),
    ):
        try:
            numeric_value = float(value)
        except (TypeError, ValueError) as exc:
            raise BacktestError(f"{name} must be numeric.") from exc
        if not math.isfinite(numeric_value) or numeric_value < 0:
            raise BacktestError(f"{name} must be finite and non-negative.")
    if not isinstance(config.min_training_observations, int) or config.min_training_observations < 3:
        raise BacktestError("Minimum training observations must be an integer of at least three.")
    if float(config.buy_amount) <= 0 or float(config.sell_amount) <= 0:
        raise BacktestError("BUY and SELL amounts must be positive.")
    if float(config.starting_cash) == 0 and float(config.starting_btc) == 0:
        raise BacktestError("Starting capital must be positive before optional contributions.")
    if float(config.fee_bps) >= 10000 or float(config.spread_bps) / 2 + float(config.slippage_bps) >= 10000:
        raise BacktestError("Fees and combined one-sided price costs must be below 100%.")
    if config.contribution_frequency not in ("weekly", "monthly"):
        raise BacktestError("Contribution frequency must be weekly or monthly.")
    return starting_date


def calculate_expanding_log_trend(
    price_data: pd.DataFrame,
    *,
    starting_date: str | pd.Timestamp,
    min_training_observations: int = 730,
    as_of=None,
) -> pd.DataFrame:
    """Compatibility entry point for the shared prior-close-only model."""
    try:
        return _calculate_expanding_log_trend(
            price_data, starting_date=starting_date,
            min_training_observations=min_training_observations, as_of=as_of,
        )
    except DecisionError as exc:
        raise BacktestError(str(exc)) from exc


def build_daily_portfolio_values(
    modeled_data: pd.DataFrame,
    ledger: pd.DataFrame,
    *,
    starting_cash: float,
    starting_btc: float,
) -> pd.DataFrame:
    """Value the post-transaction portfolio each available day without new rules."""
    required_columns = {"date", "close", "model_available"}
    missing = required_columns.difference(modeled_data.columns)
    if missing:
        raise BacktestError(f"Modeled data is missing columns: {', '.join(sorted(missing))}.")
    daily_values = modeled_data.loc[modeled_data["model_available"], ["date", "close"]].copy()
    if daily_values.empty:
        raise BacktestError("No actionable days are available after the warm-up period.")

    transaction_columns = {"date", "cash_after", "btc_holdings_after"}
    if ledger.empty:
        transactions = pd.DataFrame(
            {
                "date": pd.Series(dtype=daily_values["date"].dtype),
                "cash_after": pd.Series(dtype=float),
                "btc_holdings_after": pd.Series(dtype=float),
            }
        )
    else:
        missing_transactions = transaction_columns.difference(ledger.columns)
        if missing_transactions:
            raise BacktestError(
                f"Ledger is missing columns: {', '.join(sorted(missing_transactions))}."
            )
        transactions = ledger.loc[:, ["date", "cash_after", "btc_holdings_after"]].copy()
    daily_values = daily_values.merge(transactions, on="date", how="left")
    daily_values["cash"] = daily_values["cash_after"].ffill().fillna(float(starting_cash))
    daily_values["btc_quantity"] = (
        daily_values["btc_holdings_after"].ffill().fillna(float(starting_btc))
    )
    daily_values["btc_market_value"] = daily_values["btc_quantity"] * daily_values["close"]
    daily_values["total_portfolio_value"] = daily_values["cash"] + daily_values["btc_market_value"]
    return daily_values.drop(columns=["cash_after", "btc_holdings_after"])


def schedule_next_open_executions(
    signal_events: pd.DataFrame, modeled_data: pd.DataFrame
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Schedule a close-derived signal for the next available daily open.

    A daily signal is known only after its close. Executing it at the following
    open prevents the same-close fill from introducing execution look-ahead bias.
    Signals with no following observation are retained in an unexecuted audit.
    """
    required_event_columns = {"date", "close", "trend_price", "z_score", "signal"}
    missing_events = required_event_columns.difference(signal_events.columns)
    if missing_events:
        raise BacktestError(
            f"Signal events are missing columns: {', '.join(sorted(missing_events))}."
        )
    required_model_columns = {"date", "open", "model_available"}
    missing_model = required_model_columns.difference(modeled_data.columns)
    if missing_model:
        raise BacktestError(
            f"Modeled data is missing columns: {', '.join(sorted(missing_model))}."
        )

    executable_days = modeled_data.loc[modeled_data["model_available"], ["date", "open"]].copy()
    executable_days["date"] = pd.to_datetime(executable_days["date"], errors="coerce")
    executable_days["open"] = pd.to_numeric(executable_days["open"], errors="coerce")
    if executable_days.isna().any().any() or not np.isfinite(executable_days["open"]).all() or (executable_days["open"] <= 0).any():
        raise BacktestError("Execution days contain invalid opening prices.")
    executable_days = executable_days.sort_values("date").reset_index(drop=True)

    execution_records: list[dict[str, object]] = []
    unexecuted_records: list[dict[str, object]] = []
    for _, signal_event in signal_events.iterrows():
        signal_date = pd.Timestamp(signal_event["date"])
        following_days = executable_days.loc[executable_days["date"] > signal_date]
        if following_days.empty:
            unexecuted_records.append(
                {
                    **signal_event.to_dict(),
                    "reason": "No subsequent daily open is available for execution.",
                }
            )
            continue
        execution_day = following_days.iloc[0]
        execution_record = signal_event.to_dict()
        execution_record["signal_date"] = signal_date
        execution_record["signal_close"] = float(signal_event["close"])
        execution_record["date"] = execution_day["date"]
        execution_record["close"] = float(execution_day["open"])
        execution_record["execution_price_source"] = "next_day_open"
        execution_records.append(execution_record)

    execution_events = pd.DataFrame(execution_records)
    if execution_events.empty:
        execution_events = signal_events.head(0).copy()
        execution_events["signal_date"] = pd.Series(dtype="datetime64[ns]")
        execution_events["signal_close"] = pd.Series(dtype=float)
        execution_events["execution_price_source"] = pd.Series(dtype=str)
    unexecuted_events = pd.DataFrame(unexecuted_records)
    if unexecuted_events.empty:
        unexecuted_events = signal_events.head(0).copy()
        unexecuted_events["reason"] = pd.Series(dtype=str)
    return execution_events, unexecuted_events


def add_buy_and_hold_benchmark(
    daily_values: pd.DataFrame,
    *,
    starting_cash: float,
    starting_btc: float,
) -> pd.DataFrame:
    """Add a buy-and-hold benchmark with the same initial total capital."""
    if daily_values.empty:
        raise BacktestError("Cannot create a benchmark without daily portfolio values.")
    benchmark = daily_values.copy()
    initial_price = float(benchmark["close"].iloc[0])
    initial_capital = float(starting_cash) + float(starting_btc) * initial_price
    if initial_capital <= 0:
        raise BacktestError("Backtest requires positive initial portfolio capital.")
    benchmark_btc_quantity = initial_capital / initial_price
    benchmark["buy_and_hold_btc_quantity"] = benchmark_btc_quantity
    benchmark["buy_and_hold_value"] = benchmark_btc_quantity * benchmark["close"]
    return benchmark


def calculate_performance_metrics(values: pd.Series) -> dict[str, float]:
    """Return ending value, total return, and maximum drawdown for a value series."""
    series = pd.to_numeric(values, errors="coerce")
    if series.empty or series.isna().any() or (series <= 0).any():
        raise BacktestError("Performance values must be present and greater than zero.")
    initial_value = float(series.iloc[0])
    ending_value = float(series.iloc[-1])
    drawdowns = series / series.cummax() - 1.0
    return {
        "initial_value": initial_value,
        "ending_value": ending_value,
        "total_return": ending_value / initial_value - 1.0,
        "maximum_drawdown": float(drawdowns.min()),
    }


def run_backtest(price_data: pd.DataFrame, config: BacktestConfig, *, as_of=None) -> BacktestResult:
    """Run one configuration using expanding signals and the existing ledger engine."""
    prepared = _prepare_price_data(price_data, as_of=as_of)
    if config.ending_date is not None:
        try:
            cutoff = pd.Timestamp(config.ending_date).normalize()
        except (ValueError, TypeError) as exc:
            raise BacktestError("Ending date is invalid.") from exc
        if pd.isna(cutoff) or cutoff.tz is not None or cutoff < prepared["date"].min() or cutoff > prepared["date"].max():
            raise BacktestError("Ending date must fall within supplied completed history.")
        prepared = prepared.loc[prepared["date"] <= cutoff].reset_index(drop=True)
    starting_date = _validate_backtest_config(config, prepared)
    try:
        authoritative = build_authoritative_signals(
            prepared, config.buy_threshold, config.sell_threshold,
            min_training_observations=config.min_training_observations, as_of=as_of,
        )
    except DecisionError as exc:
        raise BacktestError(str(exc)) from exc
    expanding_data = authoritative.modeled_data.loc[
        authoritative.modeled_data["date"] >= starting_date
    ].reset_index(drop=True)
    signal_history = authoritative.signal_history.loc[
        authoritative.signal_history["date"] >= starting_date
    ].reset_index(drop=True)
    if signal_history.empty:
        raise BacktestError("No actionable dates are available with the selected warm-up period.")
    signal_events = authoritative.signal_events.loc[
        authoritative.signal_events["date"] >= starting_date
    ].reset_index(drop=True)
    execution_events, _ = schedule_next_open_executions(signal_events, expanding_data)
    execution_events["opening_price"] = execution_events["close"]
    simulation, daily_values, unexecuted_signal_events, disposition = simulate_funded_replay(
        expanding_data, signal_events, config,
    )
    execution_events["disposition"] = execution_events["signal_date"].map(disposition)
    daily_values, initial = add_funded_benchmarks(daily_values, config)
    flow = daily_values["external_contribution"]
    strategy_metrics, daily_values["strategy_return_index"] = flow_adjusted_performance(
        daily_values["total_portfolio_value"], daily_values["pre_contribution_value"], flow, initial,
    )
    benchmark_metrics, daily_values["benchmark_return_index"] = flow_adjusted_performance(
        daily_values["buy_and_hold_value"], daily_values["buy_and_hold_pre_contribution_value"], flow, initial,
    )
    passive_metrics, daily_values["passive_return_index"] = flow_adjusted_performance(
        daily_values["passive_value"], daily_values["passive_pre_contribution_value"], flow, initial,
    )
    final_state = simulation.state
    ledger = simulation.ledger
    total_contributions = float(flow.sum())
    fees = float(ledger["fee_usd"].sum())
    net_trimming = float(ledger.loc[ledger["action"] == "SELL", "net_cash_change"].sum())
    final_day = daily_values.iloc[-1]
    settings = asdict(config)
    for key in ("starting_date", "ending_date"):
        if settings[key] is not None:
            settings[key] = pd.Timestamp(settings[key]).date().isoformat()
    for key in settings.keys() - {"starting_date", "ending_date", "contribution_frequency", "min_training_observations"}:
        settings[key] = float(settings[key])
    metadata = {
        "model_version": MODEL_VERSION,
        "replay_version": "phase9-funded-cost-aware-v1",
        "settings": settings,
        "history_start": prepared["date"].iloc[0].date().isoformat(),
        "data_cutoff": prepared["date"].iloc[-1].date().isoformat(),
        "input_data_sha256": hashlib.sha256(prepared.to_csv(index=False, date_format="%Y-%m-%d").encode("utf-8")).hexdigest(),
        "contribution_timing": "UTC Monday or first calendar day of month, before opening fills, strictly after first actionable day",
        "amount_semantics": "exact gross USD excluding fee; full spread halved plus adverse slippage applied to fill price",
        "return_method": "time-weighted, split at pre-deposit open; drawdown of chained index",
        "benchmark_method": "Full BTC invests initial cash at first actionable close and subsequent cash contributions at open, inclusive of same costs; passive retains original cash/BTC and deposits as cash",
    }
    summary = {
        "starting_date": daily_values["date"].iloc[0].date().isoformat(),
        "ending_date": final_day["date"].date().isoformat(),
        "starting_cash": float(config.starting_cash),
        "starting_btc": float(config.starting_btc),
        "initial_capital": initial,
        "total_contributions": total_contributions,
        "total_funded_capital": initial + total_contributions,
        "ending_portfolio_value": strategy_metrics["ending_value"],
        "net_gain_usd": strategy_metrics["ending_value"] - initial - total_contributions,
        "ending_btc_holdings": final_state.btc_quantity,
        "net_btc_accumulated": final_state.btc_quantity - float(config.starting_btc),
        "btc_purchased": final_state.total_btc_purchased,
        "btc_sold": final_state.total_btc_sold,
        "ending_cash": final_state.cash,
        "total_buy_transactions": final_state.buy_transactions,
        "total_sell_transactions": final_state.sell_transactions,
        "dollars_spent_buying": final_state.total_amount_purchased,
        "dollars_received_selling": final_state.total_amount_sold,
        "net_cash_from_trimming": net_trimming,
        "total_fees_usd": fees,
        "total_spread_cost_usd": float(ledger["spread_cost_usd"].sum()),
        "total_slippage_cost_usd": float(ledger["slippage_cost_usd"].sum()),
        "total_execution_cost_usd": float(ledger["execution_cost_usd"].sum()),
        "average_buy_price": (
            final_state.total_amount_purchased / final_state.total_btc_purchased
            if final_state.total_btc_purchased > 0 else None
        ),
        "average_sell_price": (
            final_state.total_amount_sold / final_state.total_btc_sold
            if final_state.total_btc_sold > 0 else None
        ),
        "average_cash_exposure": float(daily_values["cash_fraction"].mean()),
        "days_with_cash": int((daily_values["cash"] > 0).sum()),
        "no_trade_fraction": float((~daily_values["trade_executed"]).mean()),
        "no_entry_fraction": float((~daily_values["rule_event"]).mean()),
        "maximum_drawdown": strategy_metrics["maximum_drawdown"],
        "total_return": strategy_metrics["total_return"],
        "benchmark_ending_value": benchmark_metrics["ending_value"],
        "benchmark_ending_btc": float(final_day["buy_and_hold_btc_quantity"]),
        "benchmark_maximum_drawdown": benchmark_metrics["maximum_drawdown"],
        "benchmark_total_return": benchmark_metrics["total_return"],
        "benchmark_net_gain_usd": benchmark_metrics["ending_value"] - initial - total_contributions,
        "benchmark_execution_cost_usd": float(daily_values["buy_and_hold_execution_cost_usd"].sum()),
        "passive_ending_value": passive_metrics["ending_value"],
        "passive_total_return": passive_metrics["total_return"],
        "passive_maximum_drawdown": passive_metrics["maximum_drawdown"],
        "passive_net_gain_usd": passive_metrics["ending_value"] - initial - total_contributions,
        "passive_ending_btc": float(final_day["passive_btc_quantity"]),
        "actionable_events": len(signal_events),
        "funding_eligible_events": len(signal_events) - sum(v == "blocked_at_signal" for v in disposition.values()),
        "executed_events": len(ledger),
        "execution_fraction": len(ledger) / len(signal_events) if len(signal_events) else None,
        "skipped_events": len(simulation.skipped_events),
        "skipped_reasons": {str(reason): int(count) for reason, count in simulation.skipped_events["reason"].value_counts().items()},
        "signal_blocked_events": sum(v == "blocked_at_signal" for v in disposition.values()),
        "fill_blocked_events": sum(v == "blocked_at_fill" for v in disposition.values()),
        "unexecuted_signals": len(unexecuted_signal_events),
        "metadata": metadata,
    }
    return BacktestResult(
        expanding_trend_data=expanding_data,
        signal_history=signal_history,
        signal_events=signal_events,
        execution_events=execution_events,
        unexecuted_signal_events=unexecuted_signal_events,
        simulation=simulation,
        daily_values=daily_values,
        summary=summary,
    )
