"""Local, transactional portfolio and one-opportunity-per-candle decision audit.

This store never sends orders. Only explicit balance reconciliation or a
manually confirmed external fill can change recorded holdings.
"""

from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
import hashlib
import json
from pathlib import Path
import sqlite3

import pandas as pd

from config import BTC_TICKER
from src.data_loader import expected_completed_date, utc_day, utc_timestamp
from src.decision import MODEL_VERSION, RuleDecision, UNAVAILABLE
from src.portfolio import PortfolioError, check_spot_trade, decimal_value
from src.signals import BUY, HOLD, SELL


CENT = Decimal("0.01")
SATOSHI = Decimal("0.00000001")
ZERO = Decimal("0")


class PortfolioStoreError(PortfolioError):
    """Invalid or conflicting local portfolio operation."""


def _exact(value, unit: Decimal, name: str, *, positive=False) -> Decimal:
    result = decimal_value(value, name, positive=positive)
    try:
        rounded = result.quantize(unit)
    except InvalidOperation as exc:
        raise PortfolioStoreError(f"{name} is outside supported precision.") from exc
    if result != rounded:
        raise PortfolioStoreError(f"{name} must use increments of {unit}.")
    return rounded


def _text(value: Decimal) -> str:
    return format(value, "f")


def _json(value) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)


def _digest(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class LocalPortfolio:
    cash: Decimal
    btc: Decimal
    minimum_cash: Decimal
    core_btc: Decimal
    revision: int
    balance_date: str
    updated_at: str

    def as_record(self) -> dict:
        return {
            "cash": _text(self.cash), "btc": _text(self.btc),
            "minimum_cash": _text(self.minimum_cash), "core_btc": _text(self.core_btc),
            "revision": self.revision, "balance_date": self.balance_date,
            "updated_at": self.updated_at,
        }


@dataclass(frozen=True)
class PortfolioDecision:
    action: str
    amount: Decimal
    reason: str
    status: str
    record_id: int | None = None
    estimated_quantity: Decimal | None = None


_SCHEMA = """
CREATE TABLE IF NOT EXISTS portfolio (
    id INTEGER PRIMARY KEY CHECK(id = 1),
    cash TEXT NOT NULL, btc TEXT NOT NULL, minimum_cash TEXT NOT NULL, core_btc TEXT NOT NULL,
    revision INTEGER NOT NULL, balance_date TEXT NOT NULL, updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS portfolio_changes (
    id INTEGER PRIMARY KEY, changed_at TEXT NOT NULL, reason TEXT NOT NULL,
    before_json TEXT, after_json TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS decisions (
    id INTEGER PRIMARY KEY,
    event_key TEXT NOT NULL UNIQUE,
    candle_date TEXT,
    evaluated_at TEXT NOT NULL,
    model_version TEXT NOT NULL,
    settings_version TEXT NOT NULL,
    settings_json TEXT NOT NULL,
    portfolio_revision INTEGER,
    previous_zone TEXT, zone TEXT, event TEXT, rule_action TEXT NOT NULL,
    reference_close TEXT, rule_amount TEXT NOT NULL,
    decision_action TEXT NOT NULL, proposed_amount TEXT NOT NULL,
    estimated_quantity TEXT, reason TEXT NOT NULL,
    status TEXT NOT NULL CHECK(status IN ('pending','confirmed','declined','blocked','hold','unavailable')),
    resolved_at TEXT, resolution_reason TEXT
);
CREATE UNIQUE INDEX IF NOT EXISTS only_one_pending
    ON decisions(status) WHERE status = 'pending';
CREATE TABLE IF NOT EXISTS transactions (
    id INTEGER PRIMARY KEY,
    decision_id INTEGER NOT NULL UNIQUE REFERENCES decisions(id),
    action TEXT NOT NULL, execution_date TEXT NOT NULL, recorded_at TEXT NOT NULL,
    price TEXT NOT NULL, quantity TEXT NOT NULL, gross_usd TEXT NOT NULL, fee_usd TEXT NOT NULL,
    cash_before TEXT NOT NULL, cash_after TEXT NOT NULL,
    btc_before TEXT NOT NULL, btc_after TEXT NOT NULL,
    deviation TEXT NOT NULL, deviation_acknowledged INTEGER NOT NULL
);
"""


class PortfolioStore:
    def __init__(self, path: Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._connection() as con:
            con.executescript(_SCHEMA)

    @contextmanager
    def _connection(self, *, write=False):
        con = sqlite3.connect(self.path, timeout=10, isolation_level=None)
        con.row_factory = sqlite3.Row
        try:
            con.execute("PRAGMA foreign_keys = ON")
            if write:
                # Serialize reads, eligibility, proposal insertion and fills
                # across dashboard sessions/processes using the same file.
                con.execute("BEGIN IMMEDIATE")
            yield con
            if write:
                con.commit()
        except Exception:
            if write:
                con.rollback()
            raise
        finally:
            con.close()

    @staticmethod
    def _portfolio(con) -> LocalPortfolio | None:
        row = con.execute("SELECT * FROM portfolio WHERE id=1").fetchone()
        if row is None:
            return None
        return LocalPortfolio(
            _exact(row["cash"], CENT, "Recorded cash"),
            _exact(row["btc"], SATOSHI, "Recorded BTC"),
            _exact(row["minimum_cash"], CENT, "Recorded minimum cash"),
            _exact(row["core_btc"], SATOSHI, "Recorded core BTC"),
            row["revision"], row["balance_date"], row["updated_at"],
        )

    @staticmethod
    def _pending(con):
        return con.execute("SELECT * FROM decisions WHERE status='pending'").fetchone()

    def portfolio(self) -> LocalPortfolio | None:
        with self._connection() as con:
            return self._portfolio(con)

    def pending(self) -> dict | None:
        with self._connection() as con:
            row = self._pending(con)
            return None if row is None else dict(row)

    def records(self, table: str) -> list[dict]:
        if table not in {"decisions", "transactions", "portfolio_changes"}:
            raise PortfolioStoreError("Unknown audit table.")
        with self._connection() as con:
            return [dict(row) for row in con.execute(f"SELECT * FROM {table} ORDER BY id DESC")]

    @staticmethod
    def _write_portfolio(con, previous, updated, reason):
        row = updated.as_record()
        con.execute(
            """INSERT INTO portfolio(id,cash,btc,minimum_cash,core_btc,revision,balance_date,updated_at)
               VALUES(1,:cash,:btc,:minimum_cash,:core_btc,:revision,:balance_date,:updated_at)
               ON CONFLICT(id) DO UPDATE SET cash=excluded.cash,btc=excluded.btc,
               minimum_cash=excluded.minimum_cash,core_btc=excluded.core_btc,
               revision=excluded.revision,balance_date=excluded.balance_date,updated_at=excluded.updated_at""",
            row,
        )
        con.execute(
            "INSERT INTO portfolio_changes(changed_at,reason,before_json,after_json) VALUES(?,?,?,?)",
            (updated.updated_at, reason, None if previous is None else _json(previous.as_record()), _json(row)),
        )

    def save_portfolio(
        self, *, cash, btc, minimum_cash, core_btc, expected_revision: int | None, as_of=None,
    ) -> LocalPortfolio:
        cash = _exact(cash, CENT, "Available USD cash")
        btc = _exact(btc, SATOSHI, "BTC holdings")
        minimum_cash = _exact(minimum_cash, CENT, "Minimum cash reserve")
        core_btc = _exact(core_btc, SATOSHI, "Core BTC holdings")
        now = utc_timestamp(as_of)
        with self._connection(write=True) as con:
            previous = self._portfolio(con)
            if (None if previous is None else previous.revision) != expected_revision:
                raise PortfolioStoreError("Portfolio changed in another session. Reload before saving.")
            if previous and (cash, btc, minimum_cash, core_btc) == (previous.cash, previous.btc, previous.minimum_cash, previous.core_btc):
                return previous
            balance_edit = previous is None or (cash, btc) != (previous.cash, previous.btc)
            if previous is not None and balance_edit and self._pending(con) is not None:
                raise PortfolioStoreError("Resolve the pending event before reconciling balances, to avoid double-counting a fill.")
            updated = LocalPortfolio(
                cash, btc, minimum_cash, core_btc,
                1 if previous is None else previous.revision + 1,
                utc_day(now).date().isoformat() if balance_edit else previous.balance_date,
                now.isoformat(),
            )
            reason = "Initial manual balances" if previous is None else ("Manual balance reconciliation" if balance_edit else "Manual reserve settings change")
            self._write_portfolio(con, previous, updated, reason)
            return updated

    def evaluate(
        self, rule: RuleDecision, *, buy_amount, sell_amount,
        min_training_observations: int, as_of=None,
    ) -> PortfolioDecision:
        """Record only the latest validated candle once, regardless of settings.

        Data/model-unavailable checks do not consume a candle that was never
        evaluated. Once an eligible candle is evaluated, a HOLD or blocked
        outcome also consumes its opportunity; no historical catch-up is issued.
        """
        now = utc_timestamp(as_of)
        buy = _exact(buy_amount, CENT, "BUY amount", positive=True)
        sell = _exact(sell_amount, CENT, "SELL amount", positive=True)
        expected = expected_completed_date(now)
        with self._connection(write=True) as con:
            portfolio = self._portfolio(con)
            settings = _json({
                "buy_threshold": rule.buy_threshold, "sell_threshold": rule.sell_threshold,
                "buy_amount": _text(buy), "sell_amount": _text(sell),
                "min_training_observations": min_training_observations,
                "minimum_cash": None if portfolio is None else _text(portfolio.minimum_cash),
                "core_btc": None if portfolio is None else _text(portfolio.core_btc),
            })
            version = _digest(settings)[:16]
            issue = None
            if rule.action == UNAVAILABLE:
                issue = rule.reason
            elif rule.date is None or pd.Timestamp(rule.date) != expected:
                issue = "Decision is not for the latest expected completed candle."
            elif rule.evaluated_at is None or utc_timestamp(rule.evaluated_at) > now or utc_day(rule.evaluated_at) != utc_day(now):
                issue = "Decision lacks a current validated evaluation timestamp."
            elif rule.action not in (BUY, SELL, HOLD) or (rule.action in (BUY, SELL) and rule.event != rule.action):
                issue = "Invalid rule action or entry event."
            elif rule.action == HOLD and (rule.event is not None or rule.proposed_amount != 0):
                issue = "HOLD cannot propose a transaction."

            if issue is not None:
                # One audit record per distinct unavailable reason/settings/day;
                # periodic refreshes do not grow the audit unboundedly.
                key = f"unavailable:{expected.date()}:{_digest(version + issue)[:20]}"
                existing = con.execute("SELECT id FROM decisions WHERE event_key=?", (key,)).fetchone()
                if existing:
                    return PortfolioDecision(UNAVAILABLE, ZERO, issue, "unavailable", existing["id"])
                return self._insert_decision(con, key, rule, now, portfolio, settings, version,
                    UNAVAILABLE, ZERO, "unavailable", issue, None)

            key = f"{BTC_TICKER}:{expected.date()}"
            existing = con.execute("SELECT * FROM decisions WHERE event_key=?", (key,)).fetchone()
            if existing is not None:
                action = UNAVAILABLE if existing["decision_action"] == UNAVAILABLE and portfolio is None else HOLD
                reason = (
                    f"This candle was already evaluated (record #{existing['id']}, {existing['status']}); "
                    "no new proposal. "
                )
                if existing["settings_version"] != version:
                    reason += "Settings changed; the recorded candle cannot be reissued. "
                reason += existing["reason"]
                return PortfolioDecision(action, ZERO, reason, existing["status"], existing["id"])

            if rule.action == HOLD:
                return self._insert_decision(con, key, rule, now, portfolio, settings, version,
                    HOLD, ZERO, "hold", rule.reason, None)
            if portfolio is None:
                return self._insert_decision(con, key, rule, now, portfolio, settings, version,
                    UNAVAILABLE, ZERO, "blocked", "No local portfolio balances recorded; entry cannot be authorized.", None)
            if self._pending(con) is not None:
                return self._insert_decision(con, key, rule, now, portfolio, settings, version,
                    HOLD, ZERO, "blocked", "Resolve the existing pending event before proposing another transaction.", None)

            amount = buy if rule.action == BUY else sell
            if _exact(rule.proposed_amount, CENT, "Rule amount", positive=True) != amount:
                return self._insert_decision(con, key, rule, now, portfolio, settings, version,
                    UNAVAILABLE, ZERO, "blocked", "Rule amount does not match the selected settings.", None)
            check = check_spot_trade(
                rule.action, cash=portfolio.cash, btc=portfolio.btc, gross_amount=amount,
                price=rule.close, minimum_cash=portfolio.minimum_cash, core_btc=portfolio.core_btc,
            )
            if check.issue:
                return self._insert_decision(con, key, rule, now, portfolio, settings, version,
                    HOLD, ZERO, "blocked", check.issue, None)
            reason = f"{rule.reason} Exact gross amount is affordable at the reference close and preserves both reserves (before any actual fees)."
            return self._insert_decision(con, key, rule, now, portfolio, settings, version,
                rule.action, amount, "pending", reason, check.quantity)

    @staticmethod
    def _insert_decision(con, key, rule, now, portfolio, settings, version, action, amount, status, reason, quantity):
        values = (
            key, None if rule.date is None else pd.Timestamp(rule.date).date().isoformat(),
            now.isoformat(), MODEL_VERSION, version, settings,
            None if portfolio is None else portfolio.revision, rule.previous_zone, rule.zone,
            rule.event, rule.action, None if rule.close is None else str(rule.close),
            str(rule.proposed_amount), action, _text(amount),
            None if quantity is None else _text(quantity), reason, status,
        )
        cursor = con.execute(
            """INSERT INTO decisions(event_key,candle_date,evaluated_at,model_version,settings_version,
               settings_json,portfolio_revision,previous_zone,zone,event,rule_action,reference_close,
               rule_amount,decision_action,proposed_amount,estimated_quantity,reason,status)
               VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""", values,
        )
        return PortfolioDecision(action, amount, reason, status, cursor.lastrowid, quantity)

    @staticmethod
    def _require_pending(con, decision_id: int):
        row = con.execute("SELECT * FROM decisions WHERE id=?", (decision_id,)).fetchone()
        if row is None or row["status"] != "pending":
            raise PortfolioStoreError("This event is not pending; it cannot be confirmed or declined again.")
        return row

    def decline(self, decision_id: int, *, as_of=None) -> None:
        now = utc_timestamp(as_of)
        with self._connection(write=True) as con:
            self._require_pending(con, decision_id)
            con.execute(
                "UPDATE decisions SET status='declined',resolved_at=?,resolution_reason=? WHERE id=?",
                (now.isoformat(), "Manually declined; no transaction recorded.", decision_id),
            )

    def confirm(
        self, decision_id: int, *, execution_date, price, quantity, fee,
        acknowledge_deviation: bool = False, as_of=None,
    ) -> dict:
        """Record an already completed external fill, never execute an order."""
        now = utc_timestamp(as_of)
        try:
            fill_day = pd.Timestamp(execution_date)
            if pd.isna(fill_day) or fill_day.tz is not None or fill_day != fill_day.normalize():
                raise ValueError("Not a UTC date label")
        except (ValueError, TypeError) as exc:
            raise PortfolioStoreError("Actual execution date must be a UTC calendar date.") from exc
        price = decimal_value(price, "Actual BTC price", positive=True)
        qty = _exact(quantity, SATOSHI, "Actual BTC quantity", positive=True)
        fee = _exact(fee, CENT, "Actual USD fee")
        try:
            gross = (price * qty).quantize(CENT, rounding=ROUND_HALF_UP)
        except InvalidOperation as exc:
            raise PortfolioStoreError("Actual gross amount is outside supported precision.") from exc
        if gross <= 0:
            raise PortfolioStoreError("Actual gross USD amount rounds to zero.")
        with self._connection(write=True) as con:
            record = self._require_pending(con, decision_id)
            portfolio = self._portfolio(con)
            if portfolio is None:
                raise PortfolioStoreError("Portfolio balances are unavailable.")
            if (
                fill_day <= pd.Timestamp(record["candle_date"])
                or fill_day > utc_day(now)
                or fill_day < pd.Timestamp(portfolio.balance_date)
                or fill_day < utc_day(record["evaluated_at"])
            ):
                raise PortfolioStoreError("Actual fill date must be on or after the proposal and recorded balance date, and not in the future.")
            check = check_spot_trade(
                record["decision_action"], cash=portfolio.cash, btc=portfolio.btc,
                gross_amount=gross, price=price, quantity=qty, fee=fee,
                minimum_cash=portfolio.minimum_cash, core_btc=portfolio.core_btc,
            )
            if check.funds_issue:
                raise PortfolioStoreError(check.funds_issue + " Actual fill cannot create negative recorded balances.")
            deviations = []
            if gross != Decimal(record["proposed_amount"]):
                deviations.append(f"Actual gross USD {_text(gross)} differs from proposed {record['proposed_amount']}.")
            if price != Decimal(record["reference_close"]):
                deviations.append("Actual execution price differs from the reference close.")
            if fee:
                deviations.append(f"Actual USD fee {_text(fee)} changes net cash.")
            if check.reserve_issue:
                deviations.append(check.reserve_issue)
            # A reserve violation is recorded as an explicit external exception,
            # never silently accepted as a feasible proposal.
            note = " ".join(deviations)
            if note and not acknowledge_deviation:
                raise PortfolioStoreError(f"Actual fill differs from proposal: {note} Acknowledge the deviation to reconcile it.")
            updated = LocalPortfolio(
                check.cash_after.quantize(CENT), check.btc_after.quantize(SATOSHI),
                portfolio.minimum_cash, portfolio.core_btc, portfolio.revision + 1,
                fill_day.date().isoformat(), now.isoformat(),
            )
            cursor = con.execute(
                """INSERT INTO transactions(decision_id,action,execution_date,recorded_at,price,quantity,
                   gross_usd,fee_usd,cash_before,cash_after,btc_before,btc_after,deviation,deviation_acknowledged)
                   VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (decision_id, record["decision_action"], fill_day.date().isoformat(), now.isoformat(),
                 _text(price), _text(qty), _text(gross), _text(fee), _text(portfolio.cash), _text(updated.cash),
                 _text(portfolio.btc), _text(updated.btc), note, int(bool(note and acknowledge_deviation))),
            )
            self._write_portfolio(con, portfolio, updated, f"Manual confirmation of decision #{decision_id}")
            con.execute(
                "UPDATE decisions SET status='confirmed',resolved_at=?,resolution_reason=? WHERE id=?",
                (now.isoformat(), "External fill manually recorded." + (" " + note if note else ""), decision_id),
            )
            return dict(con.execute("SELECT * FROM transactions WHERE id=?", (cursor.lastrowid,)).fetchone())
