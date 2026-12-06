"""Cost-aware replay and matched funding benchmarks; no live portfolio access."""

from __future__ import annotations

from decimal import Decimal
import math

import numpy as np
import pandas as pd

from src.portfolio import (
    LEDGER_COLUMNS, SKIPPED_EVENT_COLUMNS, PortfolioSimulation, PortfolioState,
    check_spot_trade, decimal_value,
)
from src.signals import BUY, SELL


ZERO = Decimal("0")
BPS = Decimal("10000")
COST_COLUMNS = (
    "signal_close", "opening_price", "fee_usd", "spread_cost_usd",
    "slippage_cost_usd", "execution_cost_usd", "net_cash_change",
)
AUDIT_COLUMNS = ("stage", "cash_before", "btc_before")


def _d(value):
    return Decimal(str(value))


def fill_terms(reference_price, action, config, gross):
    """Gross USD is fixed, fees separate; half full spread plus adverse slippage."""
    reference = _d(reference_price)
    gross = _d(gross)
    half_spread = _d(config.spread_bps) / (2 * BPS)
    slippage = _d(config.slippage_bps) / BPS
    sign = 1 if action == BUY else -1
    price = reference * (1 + sign * (half_spread + slippage))
    quantity = gross / price
    fee = gross * _d(config.fee_bps) / BPS
    spread_cost = quantity * reference * half_spread
    slippage_cost = quantity * reference * slippage
    return price, quantity, fee, spread_cost, slippage_cost


def _contribution(date, first_day, config):
    """Schedule after the first actionable close, on UTC Monday or month-start."""
    if date <= first_day or not config.contribution_amount:
        return ZERO
    due = (config.contribution_frequency == "monthly" and date.day == 1) or (
        config.contribution_frequency == "weekly" and date.weekday() == 0
    )
    return _d(config.contribution_amount) if due else ZERO


def _trade_record(event, *, date, price, amount, quantity, cash, btc, stage, opening=None,
                  fee=ZERO, spread=ZERO, slippage=ZERO):
    return {
        "date": date, "signal_date": event["date"], "action": event["signal"],
        "btc_price": float(price), "trend_price": float(event["trend_price"]),
        "z_score": float(event["z_score"]), "dollar_amount": float(amount),
        "btc_quantity": float(quantity), "signal_close": float(event["close"]),
        "opening_price": None if opening is None else float(opening),
        "fee_usd": float(fee), "spread_cost_usd": float(spread),
        "slippage_cost_usd": float(slippage), "execution_cost_usd": float(fee + spread + slippage),
        "net_cash_change": float(-(amount + fee) if event["signal"] == BUY else amount - fee),
        "stage": stage, "cash_before": float(cash), "btc_before": float(btc),
    }


def simulate_funded_replay(modeled_data, signal_events, config):
    """Check eligibility at signal close, then again at adverse next-open fill.

    Each candle is processed exactly once. Contributions arrive before any
    scheduled opening fill. No close-blocked event is revived by later funding.
    """
    days = modeled_data.loc[modeled_data["model_available"], ["date", "open", "close"]].reset_index(drop=True)
    first_day = pd.Timestamp(days.iloc[0]["date"])
    cash, btc = _d(config.starting_cash), _d(config.starting_btc)
    minimum_cash, core_btc = _d(config.minimum_cash), _d(config.core_btc)
    signal_by_date = {pd.Timestamp(e["date"]): e for e in signal_events.to_dict("records")}
    buys = sells = 0
    purchased = sold = bought_btc = sold_btc = ZERO
    cumulative = ZERO
    ledger, skipped, unfilled, daily = [], [], [], []
    disposition = {}
    pending = None

    for i, row in enumerate(days.itertuples(index=False)):
        date, opening, close = pd.Timestamp(row.date), _d(row.open), _d(row.close)
        pre_flow = cash + btc * opening
        contribution = _contribution(date, first_day, config)
        cash += contribution
        cumulative += contribution
        acted = False
        if pending is not None:
            event, amount = pending
            side = event["signal"]
            price, qty, fee, spread, slippage = fill_terms(opening, side, config, amount)
            checked = check_spot_trade(side, cash=cash, btc=btc, gross_amount=amount, price=price,
                                       minimum_cash=minimum_cash, core_btc=core_btc, fee=fee, quantity=qty)
            record = _trade_record(event, date=date, price=price, amount=amount, quantity=qty,
                                   cash=cash, btc=btc, stage="next_open", opening=opening,
                                   fee=fee, spread=spread, slippage=slippage)
            if checked.issue:
                # These values are hypothetical costs, not charged amounts.
                skipped.append({**record, "reason": checked.issue})
                disposition[pd.Timestamp(event["date"])] = "blocked_at_fill"
            else:
                cash, btc = checked.cash_after, checked.btc_after
                if side == BUY:
                    buys += 1
                    purchased += amount
                    bought_btc += qty
                else:
                    sells += 1
                    sold += amount
                    sold_btc += qty
                ledger.append({**record, "cash_after": float(cash), "btc_holdings_after": float(btc),
                               "total_portfolio_value": float(cash + btc * opening)})
                acted = True
                disposition[pd.Timestamp(event["date"])] = "executed"
            pending = None
        event = signal_by_date.get(date)
        if event is not None:
            side = event["signal"]
            amount = _d(config.buy_amount if side == BUY else config.sell_amount)
            checked = check_spot_trade(side, cash=cash, btc=btc, gross_amount=amount, price=close,
                                       minimum_cash=minimum_cash, core_btc=core_btc)
            if checked.issue:
                record = _trade_record(event, date=date, price=close, amount=amount,
                                       quantity=checked.quantity, cash=cash, btc=btc, stage="signal_close")
                skipped.append({**record, "reason": checked.issue})
                disposition[date] = "blocked_at_signal"
            elif i == len(days) - 1:
                unfilled.append({**event, "reason": "No subsequent completed daily open is available for execution."})
                disposition[date] = "unfilled_at_cutoff"
            else:
                pending = (event, amount)
        value = cash + btc * close
        daily.append({
            "date": date, "open": float(opening), "close": float(close),
            "cash": float(cash), "btc_quantity": float(btc),
            "btc_market_value": float(btc * close), "total_portfolio_value": float(value),
            "pre_contribution_value": float(pre_flow),
            "external_contribution": float(contribution), "cumulative_contributions": float(cumulative),
            "cash_fraction": float(cash / value), "trade_executed": acted, "rule_event": event is not None,
        })

    state = PortfolioState(float(cash), float(btc), float(purchased), float(sold),
                           float(bought_btc), float(sold_btc), buys, sells)
    ledger_frame = pd.DataFrame(ledger, columns=[*LEDGER_COLUMNS, *COST_COLUMNS, *AUDIT_COLUMNS])
    skipped_frame = pd.DataFrame(skipped, columns=[*SKIPPED_EVENT_COLUMNS, *COST_COLUMNS, *AUDIT_COLUMNS])
    unfilled_frame = pd.DataFrame(unfilled, columns=[*signal_events.columns, "reason"])
    return PortfolioSimulation(state, ledger_frame, skipped_frame), pd.DataFrame(daily), unfilled_frame, disposition


def _invest_budget(budget, reference_price, config):
    """Invest available benchmark cash inclusive of fee at adverse BUY price."""
    if not budget:
        return ZERO, ZERO, ZERO
    gross = budget / (1 + _d(config.fee_bps) / BPS)
    price, qty, _, spread, slippage = fill_terms(reference_price, BUY, config, gross)
    return qty, budget - gross, spread + slippage


def add_funded_benchmarks(daily, config):
    """Full BTC benchmark buys with initial cash and each identical contribution.

    Passive matched allocation holds the same starting cash/BTC and adds
    contributions to cash, with no rebalancing or transaction costs.
    """
    result = daily.copy()
    initial_cash, initial_btc = _d(config.starting_cash), _d(config.starting_btc)
    first_close = _d(result.iloc[0]["close"])
    initial = initial_cash + initial_btc * first_close
    full_btc = initial_btc
    passive_cash = initial_cash
    full_values, full_qty, full_pre, passive_values, passive_pre = [], [], [], [], []
    passive_cash_values, full_fees, full_costs = [], [], []
    for i, row in enumerate(result.itertuples(index=False)):
        opening, close, flow = _d(row.open), _d(row.close), _d(row.external_contribution)
        full_pre.append(float(initial if i == 0 else full_btc * opening))
        passive_pre.append(float(initial if i == 0 else passive_cash + initial_btc * opening))
        if i == 0:
            qty, fee, costs = _invest_budget(initial_cash, close, config)
        else:
            qty, fee, costs = _invest_budget(flow, opening, config)
        full_btc += qty
        passive_cash += flow
        full_qty.append(float(full_btc))
        full_values.append(float(full_btc * close))
        passive_cash_values.append(float(passive_cash))
        passive_values.append(float(passive_cash + initial_btc * close))
        full_fees.append(float(fee))
        full_costs.append(float(fee + costs))
    result["buy_and_hold_btc_quantity"] = full_qty
    result["buy_and_hold_value"] = full_values
    result["buy_and_hold_pre_contribution_value"] = full_pre
    result["buy_and_hold_fee_usd"] = full_fees
    result["buy_and_hold_execution_cost_usd"] = full_costs
    result["passive_cash"] = passive_cash_values
    result["passive_btc_quantity"] = float(initial_btc)
    result["passive_value"] = passive_values
    result["passive_pre_contribution_value"] = passive_pre
    result["funded_capital"] = float(initial) + result["cumulative_contributions"]
    return result, float(initial)


def flow_adjusted_performance(values, pre_flow_values, contributions, initial_value):
    """Chain subperiod returns at open before/after external deposits.

    Include the initial capital base in drawdown, including any benchmark
    initial conversion cost. Deposits are not gains.
    """
    values, pre_flow_values, contributions = map(lambda x: np.asarray(x, dtype=float),
                                                 (values, pre_flow_values, contributions))
    if not len(values) or len(values) != len(pre_flow_values) or len(values) != len(contributions) or contributions[0] != 0 or not math.isfinite(initial_value) or initial_value <= 0 or (
        not np.isfinite(values).all() or (values <= 0).any()
        or not np.isfinite(pre_flow_values).all() or (pre_flow_values <= 0).any()
        or not np.isfinite(contributions).all() or (contributions < 0).any()
    ):
        raise ValueError("Return calculation requires finite positive portfolio values and nonnegative contributions.")
    factors = np.ones(len(values))
    factors[0] = values[0] / initial_value
    for i in range(1, len(values)):
        if contributions[i]:
            factors[i] = (pre_flow_values[i] / values[i-1]) * (values[i] / (pre_flow_values[i] + contributions[i]))
        else:
            factors[i] = values[i] / values[i-1]
    index = np.cumprod(factors)
    peaks = np.maximum.accumulate(np.r_[1.0, index])[1:]
    return {
        "initial_value": float(initial_value), "ending_value": float(values[-1]),
        "total_return": float(index[-1] - 1), "maximum_drawdown": float(np.min(index / peaks - 1)),
    }, index
