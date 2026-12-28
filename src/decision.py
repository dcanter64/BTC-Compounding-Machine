"""Authoritative point-in-time valuation, threshold events and rule decisions."""

from __future__ import annotations

from dataclasses import dataclass
import math

import numpy as np
import pandas as pd

from config import BACKTEST_MIN_TRAINING_OBSERVATIONS, DEFAULT_BUY_AMOUNT, DEFAULT_SELL_AMOUNT
from src.data_loader import (
    DataValidationError, REQUIRED_COLUMNS, completed_daily_rows, validate_btc_data,
    validate_contiguous_days,
)
from src.signals import BUY, HOLD, SELL, build_signal_history, find_signal_events, validate_thresholds
from src.trend_model import add_sigma_bands, is_residual_sigma_usable


UNAVAILABLE = "UNAVAILABLE"
MODEL_VERSION = "prior-close-expanding-entry-v1"


class DecisionError(ValueError):
    """Raised when the authoritative model cannot be calculated safely."""


@dataclass(frozen=True)
class AuthoritativeSignals:
    """Prior-only model history, eligible zone states and entry-only events."""

    modeled_data: pd.DataFrame
    signal_history: pd.DataFrame
    signal_events: pd.DataFrame
    buy_threshold: float
    sell_threshold: float


@dataclass(frozen=True)
class RuleDecision:
    """A rule-only decision, not a portfolio authorization or an executed order."""

    date: pd.Timestamp | None
    close: float | None
    previous_zone: str | None
    zone: str | None
    event: str | None
    action: str
    proposed_amount: float
    reason: str
    buy_threshold: float
    sell_threshold: float
    trend_price: float | None = None
    z_score: float | None = None
    buy_threshold_price: float | None = None
    sell_threshold_price: float | None = None
    distance_to_buy: float | None = None
    distance_to_sell: float | None = None
    evaluated_at: pd.Timestamp | None = None


def prepare_price_data(price_data: pd.DataFrame, *, as_of=None) -> pd.DataFrame:
    required_columns = {"date", "close"}
    missing = required_columns.difference(price_data.columns)
    if missing:
        raise DecisionError(f"Price data is missing columns: {', '.join(sorted(missing))}.")

    try:
        prepared = completed_daily_rows(price_data, as_of)
        if {"high", "low", "volume"}.intersection(prepared.columns):
            # Real OHLCV inputs must be complete; synthetic close/open-only
            # research fixtures still support the earlier mathematical API.
            validated = validate_btc_data(prepared)
            prepared[list(REQUIRED_COLUMNS)] = validated[list(REQUIRED_COLUMNS)]
        validate_contiguous_days(prepared)
    except DataValidationError as exc:
        raise DecisionError(str(exc)) from exc
    prepared["close"] = pd.to_numeric(prepared["close"], errors="coerce")
    if "open" in prepared:
        prepared["open"] = pd.to_numeric(prepared["open"], errors="coerce")
        if not np.isfinite(prepared["open"]).all() or (prepared["open"] <= 0).any():
            raise DecisionError("Daily opening prices must be finite and positive.")
    if prepared[["date", "close"]].isna().any().any():
        raise DecisionError("Price data contains invalid dates or close prices.")
    if prepared.empty:
        raise DecisionError("No completed daily price history is available.")
    if not np.isfinite(prepared["close"]).all() or (prepared["close"] <= 0).any():
        raise DecisionError("Expanding log trend requires strictly positive close prices.")
    prepared = prepared.sort_values("date").reset_index(drop=True)
    if prepared["date"].duplicated().any():
        raise DecisionError("Price data contains duplicate dates.")
    return prepared


def calculate_expanding_log_trend(
    price_data: pd.DataFrame,
    *,
    starting_date: str | pd.Timestamp | None = None,
    min_training_observations: int = BACKTEST_MIN_TRAINING_OBSERVATIONS,
    as_of=None,
) -> pd.DataFrame:
    """Calculate each daily z-score using only prices preceding that day.

    For a date *t*, regression coefficients and residual sigma are fitted from
    observations before *t*. The close on *t* only measures that day's residual,
    preventing it (or any future observation) from influencing its own signal.
    """
    prepared = prepare_price_data(price_data, as_of=as_of)
    if not isinstance(min_training_observations, int) or min_training_observations < 3:
        raise DecisionError("Minimum training observations must be an integer of at least three.")
    try:
        start = prepared["date"].iloc[0] if starting_date is None else pd.Timestamp(starting_date).normalize()
    except (TypeError, ValueError) as exc:
        raise DecisionError("Starting date is invalid.") from exc
    if pd.isna(start) or start < prepared["date"].min() or start > prepared["date"].max():
        raise DecisionError("Starting date must fall within the supplied price history.")
    global_start = prepared["date"].iloc[0]
    days_since_start = (prepared["date"] - global_start).dt.total_seconds() / 86_400
    log_prices = np.log(prepared["close"].to_numpy(dtype=float))
    records: list[dict[str, object]] = []

    for position in range(len(prepared)):
        current_date = prepared.at[position, "date"]
        if current_date < start:
            continue
        record = prepared.iloc[position].to_dict()
        record["days_since_start"] = float(days_since_start.iloc[position])
        record["actual_log_price"] = float(log_prices[position])
        record["model_available"] = False
        record["predicted_log_price"] = np.nan
        record["trend_price"] = np.nan
        record["residual"] = np.nan
        record["residual_standard_deviation"] = np.nan
        record["z_score"] = np.nan

        if position >= min_training_observations:
            training_time = days_since_start.iloc[:position].to_numpy(dtype=float)
            training_log_prices = log_prices[:position]
            slope, intercept = np.polyfit(training_time, training_log_prices, deg=1)
            training_residuals = training_log_prices - (intercept + slope * training_time)
            sigma = float(np.std(training_residuals, ddof=0))
            if not is_residual_sigma_usable(sigma, training_log_prices):
                raise DecisionError(
                    f"Residual sigma is not usable on {current_date.date()}."
                )
            predicted_log_price = float(intercept + slope * days_since_start.iloc[position])
            residual = float(log_prices[position] - predicted_log_price)
            record.update(
                {
                    "model_available": True,
                    "predicted_log_price": predicted_log_price,
                    "trend_price": float(np.exp(predicted_log_price)),
                    "residual": residual,
                    "residual_standard_deviation": sigma,
                    "z_score": residual / sigma,
                }
            )
        records.append(record)

    result = pd.DataFrame(records)
    if result.empty:
        raise DecisionError("No data is available on or after the requested starting date.")
    return add_sigma_bands(result, result["residual_standard_deviation"])


def build_authoritative_signals(
    price_data: pd.DataFrame,
    buy_threshold: float,
    sell_threshold: float,
    *,
    min_training_observations: int = BACKTEST_MIN_TRAINING_OBSERVATIONS,
    as_of=None,
) -> AuthoritativeSignals:
    """Model the complete eligible history before any replay-date filtering.

    A replay beginning on a real crossing keeps that event; an earlier crossing
    is never replayed on the start date. The first eligible row is not an event.
    """
    buy, sell = validate_thresholds(buy_threshold, sell_threshold)
    modeled = calculate_expanding_log_trend(
        price_data, min_training_observations=min_training_observations, as_of=as_of
    )
    history = build_signal_history(modeled.loc[modeled["model_available"]], buy, sell)
    events = find_signal_events(history, buy, sell)
    return AuthoritativeSignals(modeled, history, events, buy, sell)


def latest_rule_decision(
    signals: AuthoritativeSignals,
    buy_amount: float = DEFAULT_BUY_AMOUNT,
    sell_amount: float = DEFAULT_SELL_AMOUNT,
) -> RuleDecision:
    """Explain the latest input row using the shared entry-event history.

    Thresholds are carried by the authoritative historical model. Live decisions
    additionally require the data-quality gate; funding and persistent event
    handling are outside this calculation.
    """
    buy, sell = signals.buy_threshold, signals.sell_threshold
    buy_amount, sell_amount = float(buy_amount), float(sell_amount)
    if not all(math.isfinite(amount) and amount > 0 for amount in (buy_amount, sell_amount)):
        raise DecisionError("BUY and SELL amounts must be finite and positive.")
    latest = signals.modeled_data.iloc[-1]
    date, close = pd.Timestamp(latest["date"]), float(latest["close"])
    if not latest["model_available"]:
        return RuleDecision(
            date, close, None, None, None, UNAVAILABLE, 0.0,
            "Insufficient prior observations to calculate a signal (model warm-up).",
            buy, sell,
        )

    history = signals.signal_history
    zone = str(history.iloc[-1]["signal"])
    previous_zone = str(history.iloc[-2]["signal"]) if len(history) > 1 else None
    latest_events = signals.signal_events.loc[signals.signal_events["date"] == date]
    event = str(latest_events.iloc[0]["signal"]) if not latest_events.empty else None
    if event:
        action = event
        amount = buy_amount if action == BUY else sell_amount
        reason = f"New entry into the {zone} zone from {previous_zone}."
    else:
        action = HOLD
        amount = 0.0
        if previous_zone is None:
            reason = "First eligible model observation; no preceding eligible zone to establish a crossing."
        elif zone == HOLD:
            reason = "Between the selected thresholds; no new BUY or SELL event."
        else:
            reason = f"Still inside the {zone} zone; no new threshold entry."
    sigma = float(latest["residual_standard_deviation"])
    predicted = float(latest["predicted_log_price"])
    z_score = float(latest["z_score"])
    return RuleDecision(
        date=date, close=close, previous_zone=previous_zone, zone=zone,
        event=event, action=action, proposed_amount=amount, reason=reason,
        buy_threshold=buy, sell_threshold=sell,
        trend_price=float(latest["trend_price"]), z_score=z_score,
        buy_threshold_price=float(np.exp(predicted + buy * sigma)),
        sell_threshold_price=float(np.exp(predicted + sell * sigma)),
        distance_to_buy=z_score - buy, distance_to_sell=sell - z_score,
    )
