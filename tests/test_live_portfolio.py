"""Phase 8: local feasibility, immutable opportunity identity and external-fill audit."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
import json
from threading import Barrier

import pandas as pd
import pytest

from src.decision import RuleDecision, UNAVAILABLE
from src.live_portfolio import MODEL_VERSION, PortfolioStore, PortfolioStoreError
from src.portfolio import PortfolioError, check_spot_trade
from src.signals import BUY, HOLD, SELL


NOW = pd.Timestamp("2026-10-03T12:00:00Z")


def rule(action=BUY, *, now=NOW, amount=None, price=50000, threshold=-1.5):
    date = now.normalize().tz_localize(None) - pd.DateOffset(days=1)
    event = action if action in (BUY, SELL) else None
    return RuleDecision(
        date=date, close=price, previous_zone=HOLD, zone=action if event else HOLD,
        event=event, action=action,
        proposed_amount=amount if amount is not None else (1000 if action == BUY else 500 if action == SELL else 0),
        reason="New entry" if event else "No event",
        buy_threshold=threshold, sell_threshold=2.0, z_score=-2.0 if action == BUY else 2.5,
        evaluated_at=now,
    )


def unavailable(now=NOW):
    return RuleDecision(
        date=None, close=None, previous_zone=None, zone=None, event=None, action=UNAVAILABLE,
        proposed_amount=0, reason="Provider offline", buy_threshold=-1.5, sell_threshold=2.0,
        evaluated_at=now,
    )


def initialize(store, cash="2000.00", btc="0.05000000", minimum_cash="500.00", core_btc="0.02000000", now=NOW):
    return store.save_portfolio(
        cash=cash, btc=btc, minimum_cash=minimum_cash, core_btc=core_btc,
        expected_revision=None, as_of=now,
    )


def evaluate(store, candidate, *, now=NOW, buy=1000, sell=500):
    return store.evaluate(candidate, buy_amount=buy, sell_amount=sell, min_training_observations=730, as_of=now)


def test_shared_spot_check_preserves_exact_funding_and_both_reserves():
    checked = check_spot_trade(BUY, cash="1500.00", btc=".02", gross_amount=1000, price=50000, minimum_cash=500, core_btc=".02")
    assert checked.issue is None
    assert checked.quantity == Decimal(".02")
    assert checked.cash_after == Decimal("500")
    assert checked.btc_after == Decimal(".04")
    checked = check_spot_trade(SELL, cash=500, btc=".025", gross_amount=500, price=100000, minimum_cash=500, core_btc=".02")
    assert checked.issue is None and checked.btc_after == Decimal(".02")


def test_pending_buy_does_not_change_holdings_and_confirm_is_atomic_and_durable(tmp_path):
    path = tmp_path / "portfolio.sqlite3"
    store = PortfolioStore(path)
    initial = initialize(store)
    proposal = evaluate(store, rule())
    assert (proposal.action, proposal.status, proposal.amount, proposal.estimated_quantity) == (BUY, "pending", Decimal("1000"), Decimal(".02"))
    assert store.portfolio() == initial and store.records("transactions") == []
    audit = store.records("decisions")[0]
    assert audit["event_key"] == "BTC-USD:2026-10-02"
    assert audit["model_version"] == MODEL_VERSION and audit["settings_version"]
    assert json.loads(audit["settings_json"])["minimum_cash"] == "500.00"
    assert audit["event"] == BUY and audit["portfolio_revision"] == 1
    reopened = PortfolioStore(path)
    duplicate = evaluate(reopened, rule())
    assert duplicate.action == HOLD and duplicate.amount == 0 and duplicate.record_id == proposal.record_id
    tx = reopened.confirm(proposal.record_id, execution_date="2026-10-03", price="50000", quantity=".02000000", fee="0.00", as_of=NOW)
    assert tx["gross_usd"] == "1000.00" and tx["deviation"] == ""
    state = PortfolioStore(path).portfolio()
    assert (state.cash, state.btc, state.revision) == (Decimal("1000.00"), Decimal(".07000000"), 2)
    assert reopened.pending() is None and len(reopened.records("transactions")) == 1
    assert reopened.records("decisions")[0]["status"] == "confirmed"
    with pytest.raises(PortfolioStoreError, match="not pending"):
        store.confirm(proposal.record_id, execution_date="2026-10-03", price=50000, quantity=".02", fee=0, as_of=NOW)
    assert evaluate(store, rule(threshold=-1.1), buy=1000).amount == 0
    assert store.portfolio() == state and len(store.records("transactions")) == 1


@pytest.mark.parametrize(
    "action,cash,btc,min_cash,core,reason",
    [
        (BUY, "999.99", ".05", 0, 0, "Insufficient cash"),
        (BUY, "1500", ".05", 600, 0, "Minimum cash reserve"),
        (SELL, 1000, ".001", 0, 0, "Insufficient BTC"),
        (SELL, 1000, ".01", 0, ".006", "Core BTC holdings"),
    ],
)
def test_unaffordable_or_reserve_violating_trades_are_blocked(tmp_path, action, cash, btc, min_cash, core, reason):
    store = PortfolioStore(tmp_path / "state.sqlite3")
    state = initialize(store, cash=cash, btc=btc, minimum_cash=min_cash, core_btc=core)
    result = evaluate(store, rule(action, price=100000 if action == SELL else 50000))
    assert result.action == HOLD and result.status == "blocked" and result.amount == 0
    assert reason in result.reason
    assert store.portfolio() == state and store.pending() is None


def test_missing_balances_never_authorize_and_blocked_event_is_not_reissued(tmp_path):
    store = PortfolioStore(tmp_path / "state.sqlite3")
    first = evaluate(store, rule())
    assert first.action == UNAVAILABLE and first.amount == 0 and "No local portfolio" in first.reason
    initialize(store)
    again = evaluate(store, rule())
    assert again.action == HOLD and again.amount == 0
    assert again.record_id == first.record_id and store.pending() is None


def test_no_event_hold_consumes_date_and_changed_settings_cannot_create_retroactive_entry(tmp_path):
    store = PortfolioStore(tmp_path / "state.sqlite3")
    initialize(store)
    hold = evaluate(store, rule(HOLD))
    assert hold.action == HOLD and hold.status == "hold"
    changed = evaluate(store, rule(BUY, threshold=-0.9, amount=750), buy=750)
    assert changed.action == HOLD and changed.amount == 0 and changed.record_id == hold.record_id
    assert "Settings changed" in changed.reason and len(store.records("decisions")) == 1


def test_data_unavailable_is_logged_without_consuming_unobserved_candle(tmp_path):
    store = PortfolioStore(tmp_path / "state.sqlite3")
    initialize(store)
    blocked = evaluate(store, unavailable())
    assert blocked.action == UNAVAILABLE and blocked.amount == 0
    assert evaluate(store, unavailable()).record_id == blocked.record_id
    fresh = evaluate(store, rule())
    assert fresh.action == BUY and fresh.amount == 1000
    assert len(store.records("decisions")) == 2
    later = NOW + pd.DateOffset(days=1)
    historical = evaluate(store, rule(), now=later)
    assert historical.action == UNAVAILABLE and historical.amount == 0
    assert len(store.records("transactions")) == 0


def test_declined_pending_and_blocked_later_candle_never_reissued(tmp_path):
    store = PortfolioStore(tmp_path / "state.sqlite3")
    initialize(store)
    first = evaluate(store, rule())
    tomorrow = NOW + pd.DateOffset(days=1)
    blocked = evaluate(store, rule(SELL, now=tomorrow), now=tomorrow)
    assert blocked.action == HOLD and "existing pending" in blocked.reason
    store.decline(first.record_id, as_of=tomorrow)
    assert store.pending() is None
    with pytest.raises(PortfolioStoreError, match="not pending"):
        store.decline(first.record_id, as_of=tomorrow)
    assert evaluate(store, rule(SELL, now=tomorrow), now=tomorrow).record_id == blocked.record_id
    assert store.pending() is None


def test_actual_sell_fee_and_differing_fill_are_explicitly_reconciled(tmp_path):
    store = PortfolioStore(tmp_path / "state.sqlite3")
    initialize(store, cash=500, btc=".025", minimum_cash=500, core_btc=".02")
    proposal = evaluate(store, rule(SELL, price=100000))
    assert proposal.action == SELL and proposal.estimated_quantity == Decimal(".005")
    # Actual sell was larger and consumed part of the protected core.
    with pytest.raises(PortfolioStoreError, match="Acknowledge"):
        store.confirm(proposal.record_id, execution_date="2026-10-03", price=105000, quantity=".006", fee="2.50", as_of=NOW)
    assert store.pending() is not None and store.portfolio().btc == Decimal(".025")
    saved = store.confirm(proposal.record_id, execution_date="2026-10-03", price=105000, quantity=".006", fee="2.50", acknowledge_deviation=True, as_of=NOW)
    assert saved["gross_usd"] == "630.00" and saved["fee_usd"] == "2.50"
    assert "Core BTC holdings" in saved["deviation"] and saved["deviation_acknowledged"] == 1
    assert store.portfolio().cash == Decimal("1127.50") and store.portfolio().btc == Decimal(".019")


def test_actual_sell_cannot_create_negative_btc_even_with_acknowledged_deviation(tmp_path):
    store = PortfolioStore(tmp_path / "state.sqlite3")
    original = initialize(store, cash=500, btc=".025", minimum_cash=0, core_btc=0)
    proposal = evaluate(store, rule(SELL, price=100000))
    with pytest.raises(PortfolioStoreError, match="Insufficient BTC"):
        store.confirm(proposal.record_id, execution_date="2026-10-03", price=100000, quantity=".026", fee=0, acknowledge_deviation=True, as_of=NOW)
    assert store.portfolio() == original and store.pending() is not None and not store.records("transactions")


@pytest.mark.parametrize("cash,btc,minimum,core", [(-1, 0, 0, 0), ("NaN", 0, 0, 0), ("0.001", 0, 0, 0), (0, ".000000001", 0, 0), (0, 0, "Inf", 0)])
def test_invalid_manual_balances_fail_without_creating_portfolio(tmp_path, cash, btc, minimum, core):
    store = PortfolioStore(tmp_path / "state.sqlite3")
    with pytest.raises(PortfolioError):
        initialize(store, cash=cash, btc=btc, minimum_cash=minimum, core_btc=core)
    assert store.portfolio() is None and store.records("portfolio_changes") == []


@pytest.mark.parametrize("price,quantity,fee", [(50000, ".05", 0), (50000, ".04", 1), (50000, ".02", -1), (0, ".02", 0)])
def test_invalid_actual_buy_never_mutates_balance_even_with_exception_ack(tmp_path, price, quantity, fee):
    store = PortfolioStore(tmp_path / "state.sqlite3")
    original = initialize(store, minimum_cash=0)
    proposal = evaluate(store, rule())
    with pytest.raises(PortfolioError):
        store.confirm(proposal.record_id, execution_date="2026-10-03", price=price, quantity=quantity, fee=fee, acknowledge_deviation=True, as_of=NOW)
    assert store.portfolio() == original and store.pending() is not None and not store.records("transactions")


@pytest.mark.parametrize("date", ["2026-10-02", "2026-10-04", "not a date"])
def test_actual_fill_date_cannot_precede_proposal_or_be_future(tmp_path, date):
    store = PortfolioStore(tmp_path / "state.sqlite3")
    initialize(store)
    proposal = evaluate(store, rule())
    with pytest.raises(PortfolioStoreError, match="date"):
        store.confirm(proposal.record_id, execution_date=date, price=50000, quantity=".02", fee=0, as_of=NOW)


def test_manual_balance_changes_have_revision_audit_and_pending_reconciliation_guard(tmp_path):
    store = PortfolioStore(tmp_path / "state.sqlite3")
    original = initialize(store)
    proposal = evaluate(store, rule())
    with pytest.raises(PortfolioStoreError, match="pending event"):
        store.save_portfolio(cash=3000, btc=".05", minimum_cash=500, core_btc=".02", expected_revision=original.revision, as_of=NOW)
    revised = store.save_portfolio(cash=2000, btc=".05", minimum_cash=1500, core_btc=".02", expected_revision=original.revision, as_of=NOW)
    with pytest.raises(PortfolioStoreError, match="another session"):
        store.save_portfolio(cash=2000, btc=".05", minimum_cash=0, core_btc=0, expected_revision=original.revision, as_of=NOW)
    # Reserve preference changed after the proposal; actual external fill must be acknowledged.
    with pytest.raises(PortfolioStoreError, match="Minimum cash reserve"):
        store.confirm(proposal.record_id, execution_date="2026-10-03", price=50000, quantity=".02", fee=0, as_of=NOW)
    assert store.portfolio() == revised
    store.decline(proposal.record_id, as_of=NOW)
    reconciled = store.save_portfolio(cash=2500, btc=".06", minimum_cash=1500, core_btc=".02", expected_revision=revised.revision, as_of=NOW)
    assert reconciled.revision == 3 and len(store.records("portfolio_changes")) == 3


def test_two_concurrent_sessions_issue_one_proposal_and_record_one_fill(tmp_path):
    path = tmp_path / "state.sqlite3"
    store = PortfolioStore(path)
    initialize(store)
    barrier = Barrier(2)
    def propose():
        session = PortfolioStore(path)
        barrier.wait(timeout=5)
        return evaluate(session, rule())
    with ThreadPoolExecutor(max_workers=2) as executor:
        a, b = list(executor.map(lambda _: propose(), range(2)))
    assert sorted([a.action, b.action]) == [BUY, HOLD]
    assert a.record_id == b.record_id and len(store.records("decisions")) == 1
    barrier = Barrier(2)
    def confirm():
        session = PortfolioStore(path)
        barrier.wait(timeout=5)
        try:
            session.confirm(a.record_id, execution_date="2026-10-03", price=50000, quantity=".02", fee=0, as_of=NOW)
            return True
        except PortfolioStoreError:
            return False
    with ThreadPoolExecutor(max_workers=2) as executor:
        assert sorted(executor.map(lambda _: confirm(), range(2))) == [False, True]
    assert len(store.records("transactions")) == 1 and store.portfolio().cash == Decimal("1000")
