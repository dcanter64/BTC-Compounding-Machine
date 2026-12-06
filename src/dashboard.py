"""Pure dashboard calculations using the authoritative rule model."""

from __future__ import annotations

from dataclasses import dataclass, replace

import pandas as pd

from config import BACKTEST_MIN_TRAINING_OBSERVATIONS, DEFAULT_BUY_AMOUNT, DEFAULT_SELL_AMOUNT
from src.data_loader import MarketDataSnapshot, utc_timestamp
from src.decision import (
    AuthoritativeSignals,
    RuleDecision,
    build_authoritative_signals,
    latest_rule_decision,
    UNAVAILABLE,
)
from src.trend_model import LogTrendResult, TrendCalculationError, fit_log_trend


@dataclass(frozen=True)
class CurrentDashboardState:
    """Current rule decision and two explicitly distinct valuation histories."""

    authoritative: AuthoritativeSignals
    decision: RuleDecision
    retrospective_trend: LogTrendResult | None

    @property
    def signal_history(self) -> pd.DataFrame:
        return self.authoritative.signal_history

    @property
    def signal_events(self) -> pd.DataFrame:
        return self.authoritative.signal_events


def build_current_dashboard_state(
    price_data: pd.DataFrame,
    buy_threshold: float,
    sell_threshold: float,
    buy_amount: float = DEFAULT_BUY_AMOUNT,
    sell_amount: float = DEFAULT_SELL_AMOUNT,
    *,
    min_training_observations: int = BACKTEST_MIN_TRAINING_OBSERVATIONS,
    as_of=None,
) -> CurrentDashboardState:
    """Evaluate completed historical data; live presentation also requires the data gate."""
    authoritative = build_authoritative_signals(
        price_data, buy_threshold, sell_threshold,
        min_training_observations=min_training_observations, as_of=as_of,
    )
    decision = latest_rule_decision(authoritative, buy_amount, sell_amount)
    try:
        retrospective = fit_log_trend(authoritative.modeled_data)
    except TrendCalculationError:
        # A descriptive fit is optional and cannot determine the rule decision.
        retrospective = None
    return CurrentDashboardState(authoritative, decision, retrospective)


def gate_live_decision(
    snapshot: MarketDataSnapshot,
    candidate: RuleDecision | None,
    buy_threshold: float,
    sell_threshold: float,
    *,
    as_of=None,
    model_error: str | None = None,
) -> RuleDecision:
    """Never publish an action unless its exact completed input is decision-ready."""
    evaluated = utc_timestamp(as_of)
    issue = snapshot.decision_issue(evaluated)
    if issue is None:
        if candidate is None:
            issue = model_error or "The authoritative model is unavailable."
        elif candidate.date != snapshot.latest_completed_date:
            issue = "Model decision does not match the validated latest completed candle."
        elif candidate.close != float(snapshot.history.iloc[-1]["close"]):
            issue = "Model decision does not match the validated latest close."
        elif (candidate.buy_threshold, candidate.sell_threshold) != (buy_threshold, sell_threshold):
            issue = "Model decision does not match the selected thresholds."
    if issue is not None:
        return RuleDecision(
            date=None, close=None, previous_zone=None, zone=None, event=None,
            action=UNAVAILABLE, proposed_amount=0.0, reason=issue,
            buy_threshold=buy_threshold, sell_threshold=sell_threshold,
            evaluated_at=evaluated,
        )
    return replace(candidate, evaluated_at=evaluated)
