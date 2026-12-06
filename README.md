# BTC Compounding Machine

A transparent Bitcoin valuation tool inspired by the simple framework: buy
weakness, sell strength, and sell less than you buy. It is not a price
prediction system and does not reproduce any proprietary methodology.

## Current scope: Phases 1–10 (validation complete)

Phase 1 retrieves daily `BTC-USD` OHLCV data from Yahoo Finance, validates it,
caches it locally, and fits a long-term linear trend in natural-log closing
prices. It produces a **BTC Price vs Log Trend** chart with ±1σ and ±2σ price
bands. Phase 2 adds transparent BUY, SELL, and HOLD valuation zones and marks
only entries into the configured BUY or SELL zones. Signal-driven, spot-only
portfolio accounting, a transaction ledger, an expanding-window historical
backtest, and a Streamlit dashboard are implemented. No exchange integration or
live order execution exists.

Phase 10 validated the decision contract and compared 33 fixed retrospective
chronological scenarios plus six supplemental declining-year stress scenarios.
The software validation passed, but historical investment superiority was not
established and **formal release is not cleared**: the installed Pillow and
Streamlit versions differ from declared requirements, and a clean dependency
installation and fresh vulnerability audit are still required. See the
[Phase 10 validation and readiness report](validation/phase10_report.md).

## Setup

Python 3.11 or newer is required; the Phase 10 validation used Python 3.12.10.
Create a project-local virtual environment if one is not already present.

```powershell
python -m venv .venv  # only if .venv does not already exist
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
python -m pip check
```

The Phase 10 local dependency-resolution gate remains open. Do not weaken the
declared requirements to bypass installation or vulnerability-audit failures.

## Run the signal workflow

```powershell
python run_phase2.py
```

The chart is written to `output/btc_price_vs_log_trend.png`. Completed daily data
is cached at `data/cache/btc_usd_daily.csv`, with refresh provenance in a local
`.csv.meta.json` sidecar. A refresh overlaps the prior seven days so provider
corrections can replace recent cached rows. Historical CLI scripts may use a
validated contiguous cache no more than three days stale; that does not make
the cache decision-ready for the dashboard.
The historical entry-only event table is written to `output/signal_events.csv`.
This Phase 2 chart and event table use the retrospective full-history fit. They
are descriptive only; use the dashboard's authoritative prior-close-only
portfolio decision or historical backtest to evaluate rule behavior.

## Run the dashboard

```powershell
.\start_dashboard.bat
```

Double-clicking `start_dashboard.bat` in File Explorer provides the same
project-local launch path. It verifies that `.venv` exists and starts
Streamlit with that environment. To run it manually from an activated virtual
environment instead, use `python -m streamlit run app.py`.

The dashboard presents the latest **portfolio decision** first, followed by the
valuation zone, preceding zone, rule threshold entry, proposed dollar amount,
funding status, audit lifecycle and explanation. A day that remains in a BUY or
SELL zone displays HOLD with no new event and a $0 proposed amount. A new entry
can become a BUY or SELL proposal only if data are validated, recorded capital
is sufficient and both reserve floors are maintained. Insufficient warm-up
history or missing portfolio information for an entry displays UNAVAILABLE.

The dashboard also shows the latest supplied BTC close, prior-close-only trend,
z-score, editable thresholds and amounts, indicative threshold prices and
distances, the historical rule-event chart and table, a separate retrospective
valuation chart, backtest transaction history, and portfolio/benchmark summaries.
Changing any of the four strategy settings recalculates the relevant rule
history and backtest results, but never reissues a previously evaluated
completed-candle opportunity in the local portfolio audit.

Phase 7 requires a validated completed daily candle before presenting any
current candidate. The data panel shows readiness, expected and available
closed dates, provider/cache status, last successful refresh and evaluation
timestamps in UTC. If the gate is blocked or the model cannot be evaluated,
the rule decision is UNAVAILABLE, with no new event and $0 proposed. Valid
older data may still be viewed in a clearly labeled descriptive chart.

The dashboard rechecks readiness periodically (every 60 seconds with the
dashboard open), refreshes its market-data cache every 15 minutes or on demand
with **Refresh market data**, and invalidates the fetch cache at the UTC day
boundary. Phase 8 applies a separate local portfolio and durable one-candle
opportunity audit after that data gate. No real order is placed.

### Using the local portfolio (Phase 8)

1. Expand **Initialize or reconcile local balances and reserves**. Enter the
   available USD cash, BTC holdings, minimum USD cash reserve, and core BTC
   to retain. Save explicitly; no synthetic balances are assumed. USD inputs
   use cents and BTC inputs support eight decimal places.
2. The next newly evaluated eligible candle is checked against both reserves.
   A proposed BUY spends the configured exact gross USD amount; a proposed
   SELL trims the configured exact gross USD amount. The reference close
   estimates BTC quantity, excluding as-yet-unknown fees or price changes.
   Insufficient funds or a reserve breach produces HOLD and a $0 proposal.
   A warning is shown when the selected SELL amount is not smaller than BUY.
3. A feasible proposal is recorded as **pending**, without changing balances.
   It is never a real order. The same UTC candle cannot produce a second
   proposal, even after a restart, setting change, revised data, or a balance
   update. This also applies to HOLD and blocked candles, including an entry
   evaluated before local balances were initialized. There is no historical
   catch-up. Data/model-unavailable checks are logged separately; a candle that
   could not be evaluated can be evaluated when its current data become valid.
4. Resolve a pending record in **Reconcile or Decline**. If no external trade
   occurred, decline it. If a trade already occurred and is not yet included in
   the local balances, enter the actual UTC fill date, USD/BTC price, BTC
   quantity and USD fee, and explicitly confirm. Gross USD is price times
   quantity rounded to cents; BUY subtracts gross plus fee, SELL adds gross
   less fee. Differing gross amounts, execution prices, fees and any reserve
   exception must be acknowledged and are recorded in the audit. No negative
   resulting cash or BTC is permitted, even with acknowledgment.
5. Confirmed fills update cash/BTC and the ledger atomically; a confirmed or
   declined record cannot be handled again. At most one unresolved pending
   event is allowed. A later eligible entry is blocked while it remains
   pending. Resolve it before manually reconciling cash/BTC balances. Reserve
   settings may be changed independently, with later fills checked against
   the recorded current reserves.

Actual local balances, explicit balance revisions, decision records (including
model/settings version, event date, rule action, final decision and lifecycle)
and manually confirmed transactions are stored in
`data/local/portfolio.sqlite3`. SQLite transactions and unique keys protect
against repeated proposals or confirmations by concurrent dashboard sessions
using this same local database. The audit is viewable in the dashboard and
does not modify the separate historical simulation. Initialize and reconcile
balances accurately; the application cannot independently verify actual
holdings or execution. Phase 9 extends historical execution assumptions below.

## Run a ledger replay

The command defaults are synthetic examples: `$1,000.00` cash and `0 BTC`.
Supply balances that were actually available at the beginning of a historical
replay instead when appropriate.

```powershell
python run_phase3.py

# Optional override for a specific replay starting state
python run_phase3.py --starting-cash <dollars> --starting-btc <btc>
```

This produces `output/portfolio_ledger.csv` for executed transactions and
`output/skipped_events.csv` for unaffordable exact-dollar events. BUYs and
SELLs are never partially filled, and the engine never permits negative cash or
BTC. No exchange is contacted and no live order is placed.

## Run the historical backtest

The default backtest starts on `2017-01-01` with `$1,000.00` cash and `0 BTC`.
It uses a 730-observation warm-up period (overridable on the CLI). Replay dates,
funding, reserves and execution assumptions can be overridden from the
dashboard's independent simulation settings or the command line. Choose
the inclusive start/end dates, initial cash/BTC, reserve floors, fee, full
bid-ask spread, adverse slippage, and optional weekly/monthly cash deposits.
Starting capital must be positive; zero costs and zero deposits are the
default regression mode. No simulation setting changes the actual local ledger.

```powershell
python run_phase4.py

# Example override
python run_phase4.py --starting-date 2018-01-01 --starting-cash 2000 --starting-btc 0

# Illustrative cost/funding assumptions, not live quotes or recommendations
python run_phase4.py --starting-date 2018-01-01 --ending-date 2026-12-04 --starting-cash 10000 --starting-btc 0 --minimum-cash 500 --fee-bps 25 --spread-bps 20 --slippage-bps 10 --contribution-amount 100 --contribution-frequency monthly --output-dir output/example_replay

# Reproduce the saved Phase 9 default scenario without a provider refresh
python run_phase4.py --price-file output/phase9_validation/completed_price_input.csv --ending-date 2026-12-04 --output-dir output/reproduced_default
```

The run writes the transaction ledger, skipped-event audit, signal and potential
execution-event tables (with final disposition), unfilled events at cutoff,
daily portfolio values, JSON summary and matched-benchmark chart to `output/`
or the supplied output directory. The dashboard also supports CSV/JSON downloads.
The JSON metadata contains the model/replay version, all settings, actual data
cutoff and a SHA-256 digest of the normalized price input. Supply an already
completed historical CSV with `--price-file` to reproduce results against a
fixed data snapshot rather than updated provider history.

## Run tests

```powershell
python -m pytest
```

### Reproduce Phase 10 validation

The fixed [main matrix](validation/phase10_matrix.json) and supplemental
[stress matrix](validation/phase10_stress_matrix.json) use the saved Phase 9
completed-price input. The runner verifies its SHA-256 before any replay; it
does not fetch a provider, change actual balances, or optimize settings.

```powershell
python run_phase10_validation.py
python run_phase10_validation.py --matrix validation/phase10_stress_matrix.json --output-dir output/phase10_validation/stress
```

The local generated reports include all scenario settings, executed/skipped
events, funding-adjusted metrics and matched comparisons. The full history
was available during earlier development, so the holdouts are retrospective,
not genuinely unseen prospective tests. Main cases underperformed full BTC
buy-and-hold; the declining-year stress cases had smaller losses than full BTC
but often lagged the matched passive allocation. No parameter changes were
selected from these results. Review the full report before using the research
tool and require successful declared-environment CI tests and a fresh
dependency audit before formal release.

## Methodology

For each daily close, the model fits:

```text
ln(close_t) = intercept + slope × days_since_start + residual_t
```

`days_since_start` is the exact number of 24-hour days since the first usable
BTC observation. The regression uses ordinary least squares through
`numpy.polyfit`. Trend price is `exp(predicted_log_price)`. Residual sigma is
the population standard deviation (`ddof=0`) of all residuals in the fitted
dataset, and `z_score = residual / sigma`.

A sigma-band price is calculated in log space and then converted back:

```text
band_price(k) = exp(predicted_log_price + k × residual_sigma)
```

The bands are therefore multiplicative in dollar terms, rather than a fixed
dollar distance from the trend.

## Signals

The default thresholds are BUY at −1.50 sigma and SELL at +2.00 sigma. The
configuration requires the BUY threshold to be strictly lower than the SELL
threshold, preventing overlapping zones.

```text
z_score <= buy_threshold   -> BUY
z_score >= sell_threshold  -> SELL
otherwise                  -> HOLD
```

An event is created only when the daily state enters a BUY or SELL zone from a
different state. Remaining in the same zone creates no further event. The first
available historical row is never treated as an event because it has no prior
day from which to establish a crossing.

### Authoritative rule decisions (Phase 6)

`src/decision.py` provides the shared prior-close-only expanding model and
entry-only signal history used by the dashboard and historical backtest. The
default warm-up is 730 prior observations. The current rule result is derived
from this history, not from a second regression fitted to all current data:

| Valuation situation | Event | Rule action |
| --- | --- | --- |
| New entry into BUY zone | BUY | BUY candidate |
| Remains inside BUY zone | None | HOLD, $0 |
| Between thresholds | None | HOLD, $0 |
| New entry into SELL zone | SELL | SELL candidate |
| Remains inside SELL zone | None | HOLD, $0 |
| First eligible model row | None | HOLD, no prior state |
| Insufficient warm-up history | None | UNAVAILABLE |

The rule decision reports the evaluated date, previous/current zone, event,
action, proposed amount, and explanation. It also reports threshold prices
calculated from that day's prior-only regression and residual sigma; these are
indicative valuation levels, not guaranteed execution prices.

### Completed-candle and data-quality gate (Phase 7)

BTC daily candle dates identify the start of a 24-hour UTC day. A candle for
date D is eligible only from 00:00 UTC on D+1, after a successful provider
response containing that completed candle. The expected latest closed date is
yesterday in UTC, including weekends. The Yahoo Finance request uses a daily
interval, an inclusive start and exclusive end at the current UTC date, with
timezone information retained. Returned daily timestamps must resolve to UTC
midnight. Even if a provider returns the current day's partial row, it is
excluded; future-dated rows are rejected.

Market data must have finite positive OHLC values, coherent high/low ranges,
finite nonnegative volume, unique daily dates, and consecutive daily coverage
from the configured history start. The application does not fill missing days
or infer a crossing across a gap. A source that is unavailable, missing the
expected closed candle, invalid, or stale causes UNAVAILABLE, even if older
cache data can still be displayed. Cache refresh metadata is bound to the CSV
contents; the unverified tail of a legacy cache cannot be treated as finalized
until refetched. Both dashboard and historical replay exclude unfinished
candles. A direct historical replay can intentionally end on an older valid
date, but does not authorize a current decision.

## Historical backtest methodology

For every backtest date, the log-price regression and residual sigma are fit
using only prior daily closes. The current close is then compared with that
prior-data trend to calculate its z-score. A signal known at that day’s close is
executed at the following available day’s opening price, never at the same
close. This avoids fitting a signal with future data or filling it at a price
that was only known after the signal was calculated.

### Capital eligibility, cost and funding assumptions (Phase 9)

- A rule entry passes the same exact-dollar spot and reserve checks as the
  local decision workflow at its signal close. Failed entries are recorded
  as skipped and cannot be resurrected by a later deposit or price change.
  Eligible entries are rechecked at the next completed daily open, including
  modeled costs and the updated balances; no partial fill is assumed. A last-day
  eligible entry without a subsequent open is recorded as unfilled.
- BUY/SELL amounts are fixed **gross USD**, excluding fees. With opening
  reference price P, full spread S bps and one-sided slippage L bps, BUY fill
  price = P × (1 + (S/2 + L)/10000); SELL fill price = P × (1 − (S/2 + L)/10000).
  BTC quantity = gross / fill price; fee = gross × fee_bps / 10000. BUY spends
  gross plus fee; SELL receives gross less fee. Spread and slippage affect the
  fill price and are not debited again. Both reserve floors must remain met.
  Simulated quantities and costs retain fractional precision, unlike actual
  manually recorded fills, which use cents and satoshis.
- Ledger rows identify the reference close/open, execution price, fee,
  spread/slippage cost, net cash change and before/after balances. The ledger
  values holdings at the unadjusted execution-day open; daily values use the
  daily close. Skipped-row costs are hypothetical, never charged.
- Optional deposits occur on UTC Mondays (weekly) or the first calendar day
  of each month (monthly), strictly after the first actionable day. Deposits
  enter cash before that day's opening fill and are recorded separately.
- The first actionable close values the starting capital. Full BTC buy-and-hold
  retains starting BTC, invests initial cash at that close, and invests identical
  external contributions at their day's open, all inclusive of the same modeled
  BUY costs. The matched passive benchmark retains the identical starting
  cash/BTC and holds identical contributions in cash, with no trades.
- The report shows ending value, net gain excluding deposits, net BTC
  accumulation, BTC purchased/sold, net cash from trimming, average cash
  exposure (mean daily cash/portfolio value), no-trade and no-entry fractions,
  funding failures and reasons, and benchmark comparisons.
- Return is time-weighted. On a contribution day the factor is
  (pre-deposit opening value / previous close value) × (end-of-day value /
  (pre-deposit opening value + deposit)); on other days it is end value /
  previous end value. The initial benchmark conversion cost is included.
  Maximum drawdown is measured on the chained return index (including the
  initial base), not on a balance inflated by contributions. Zero deposits and
  zero costs reproduce earlier baseline assumptions.

The dashboard and historical backtest both use the authoritative expanding
signal history. Crossings are identified before filtering to the configured
replay start: a genuine event on the first replay date is retained, but an
event from before the replay start is not issued again. The first eligible
model row has no predecessor and never creates a crossing. The separate
retrospective chart fits the complete supplied history and is descriptive only;
it is not used to calculate decisions or historical execution events.

## Portfolio accounting (Phase 3 baseline)

For an executed BUY, the engine spends the exact configured dollar amount and
adds `buy_amount / BTC_price` to holdings. For an executed SELL, it receives the
exact configured dollar amount and removes `sell_amount / BTC_price` from
holdings. A transaction is skipped, with an audit record, when the exact amount
cannot be funded by cash or existing BTC.

These are the zero-cost gross transaction semantics of the original synthetic
ledger replay. The Phase 9 backtest includes modeled costs and reserve checks
as described above. Actual locally recorded fills use their entered price,
quantity and USD fee; actual recorded balances change only on manual confirmation
or explicit manual reconciliation.

The portfolio summary reports cash, BTC quantity, BTC market value, total
portfolio value, dollars purchased and sold, transaction counts, and
BTC-weighted average BUY and SELL prices.

## Limitations

- Yahoo Finance is an external source and can be unavailable, delayed, or corrected.
- Completion means the UTC candle interval has elapsed and the provider has
  returned the required daily row after that boundary; it is not a guarantee
  against later provider corrections. A dashboard is evaluated at its displayed
  timestamp, not a continuously executing trading system.
- Local portfolio eligibility is estimated using user-entered balances and the
  reference close, before actual fees; it is not an exchange quote, order, or
  guarantee of execution. Manual fill reconciliation currently supports USD
  fees only. Retain accurate current balances and record external fill
  deviations explicitly. The database protects one local record per candle,
  not external orders or independently synchronized databases.
- The full-history fit used by the Phase 1/2 visualisation is descriptive. The
  Phase 4 backtest instead uses an expanding calculation based only on prior
  closes.
- The Phase 3 ledger replay is accounting verification, not a historical
  backtest. It has no benchmark, performance metrics, or look-ahead-bias
  mitigation; those belong to Phase 4.
- Historical fills are assumptions based on daily opens plus configurable
  fee/spread/slippage costs; taxes, liquidity constraints and exchange outages
  are not modeled. Costs are illustrative, not verified exchange-specific quotes.
- The log trend is a mathematical model, not a law; Bitcoin can remain far
  above or below it for extended periods.
- Phase 10 found material sensitivity to the training-history origin and to
  fixed threshold choices; historical returns do not establish investment
  superiority or guaranteed BTC accumulation. See the validation report.
- Historical performance does not guarantee future results. This tool simplifies
  a decision process; it does not predict prices.

## Security and privacy

Do not commit wallet addresses, exchange credentials, API keys, seed phrases,
or personal portfolio balances. Local environment files, cached market data,
the local SQLite portfolio directory, and generated reports are excluded by
`.gitignore`. The SQLite file is not encrypted; protect it and be aware that
a cloud-synchronized project directory may synchronize the local file. Use one
local database rather than separate synchronized copies for concurrent use.
The GitHub Actions workflow is configured to install the declared requirements,
check installed dependency consistency, run automated tests and audit
dependencies. A successful run and review are required before formal release;
the local Phase 10 validation did not complete a fresh vulnerability audit.

## License

This project is licensed under the MIT License. See [LICENSE](LICENSE).
