# BTC Compounding Machine — Development Roadmap

## Project Goal

Build a simple, transparent Bitcoin compounding system inspired by Raoul Pal's description of the GMI Compounding Machine.

The core philosophy is:

> Buy weakness. Sell strength. Sell less than you buy. Hold the rest.

The purpose of the application is to reduce investment decisions to a very small number of rules.

The user chooses:

- How oversold Bitcoin must become before buying.
- How overbought Bitcoin must become before selling.
- How much money to deploy on each BUY signal.
- How much Bitcoin value to sell on each SELL signal.

The system then calculates Bitcoin's position relative to a long-term logarithmic trend and produces one of three **valuation zones**:

    BUY
    SELL
    HOLD

Phases 6–8 distinguish zone membership from a newly entered threshold and a portfolio-aware decision. The authoritative final decision is BUY or SELL (a recorded, feasible proposal, never an order), HOLD (no new action), or UNAVAILABLE (the required data or portfolio information is not usable). See the current decision contract in the refinement section below.

The goal is not frequent trading.

Most of the time, the system should say:

    HOLD

This project is inspired by the general framework described publicly by Raoul Pal. It is not intended to reproduce or reverse-engineer any proprietary GMI methodology.

Our implementation must remain transparent so every calculation can be inspected and understood.

---

## Implementation Status

Last reviewed: 2026-12-16

Status legend:

- `[X]` complete
- `[ ]` not started
- `[-]` partially complete

- [X] **Phase 1.** Daily BTC-USD retrieval, strict validation, local caching, log-price regression, residual sigma/z-scores, price-space sigma bands, and the baseline chart are implemented and tested.
- [X] **Phase 2.** Configurable BUY/SELL/HOLD states, entry-only threshold-crossing events, the signal-event CSV, and chart markers are implemented and tested.
- [X] **Phase 3.** A spot-only, exact-dollar ledger engine, skipped-event audit, and portfolio summary are implemented and tested. It is not a historical backtest.
- [X] **Phase 4.** The backtest uses prior-close-only expanding regressions, next-day-open execution, the existing Phase 2 signals and Phase 3 ledger, equivalent-capital buy-and-hold, daily valuation, total return, maximum drawdown, CSV/JSON reports, and a comparison chart.
- [X] **Phase 5.** The Streamlit dashboard shows current valuation and signal state, editable strategy settings, threshold prices/distances, marked trend and backtest charts, transaction history, and portfolio/benchmark summaries. It was launched and smoke-tested locally.
- [X] **Phase 6.** Unified the authoritative prior-close-only decision engine across dashboard and backtest; separated valuation zones, entry events, rule decisions, and proposed amounts; verified the dashboard, charts, and replay boundary behavior.
- [X] **Phase 7.** Enforced completed UTC daily candles, validated contiguous OHLCV history, freshness and refresh provenance, an explicit fail-closed UNAVAILABLE decision, and dashboard rechecks at the UTC date boundary.
- [X] **Phase 8.** Added local cash/BTC balances and reserve floors, exact-dollar affordability checks, one-candle persistent decision audit, duplicate prevention, and manual external-fill reconciliation.
- [X] **Phase 9.** Added independently configurable replay dates/capital/reserves, cost-aware two-stage eligibility, matched contribution schedules and benchmarks, flow-adjusted performance, accumulation metrics and reproducible reports.
- [X] **Phase 10.** Completed rule consistency, retrospective robustness/stress testing and release assessment. Formal release is not cleared pending declared-environment and fresh security-audit verification.

**Validation and release checkpoint:** Phases 1–10 are complete. The final local functional suite passed 146 tests and the 39 historical scenarios reconciled; the investment strategy did not establish consistent superiority or guaranteed accumulation. Formal release remains **not cleared**: the installed Pillow/Streamlit versions fall below declared minimums and a clean dependency installation, full-suite run and fresh vulnerability audit in the declared environment are outstanding. See [Phase 10 validation report](validation/phase10_report.md).

The yfinance 1.x download API was checked against 1.8.0; the focused data-loader suite passed, including normalization of its MultiIndex price columns. The dependency range now allows yfinance 1.x. This validates the tested API and output shape, not live Yahoo Finance availability.

Phase 3 uses synthetic example defaults of $1,000.00 cash and 0 BTC. They must not be treated as historical starting balances; users should supply balances that were actually available at the start of their replay period without committing private portfolio information.

---

# Core Philosophy

The application should embody a very simple idea:

    Bitcoin becomes unusually cheap relative to long-term trend -> BUY

    Bitcoin becomes unusually expensive relative to long-term trend -> SELL

    Otherwise -> HOLD

The user determines what "cheap" and "expensive" mean by selecting standard-deviation thresholds.

Initial example:

    BUY at -1.5σ

    SELL at +2.0σ

The user also selects transaction amounts.

Example:

    BUY $1,000

    SELL $500

Because the SELL amount is smaller than the BUY amount, the strategy is intended to accumulate Bitcoin while occasionally harvesting gains during periods of extreme strength. This is an objective, not a guaranteed result: price, actual trade quantity, capital constraints and skipped events all matter. Phase 10 found cases with negative net BTC accumulation.

The application should make this process mechanical rather than emotional.

---

# Development Rule

Do not build the entire application at once.

Work through this roadmap one phase at a time.

For every phase:

1. Implement only that phase.
2. Run the relevant tests.
3. Verify the calculations.
4. Update documentation if necessary.
5. Summarize what was completed.
6. Stop.
7. Wait for explicit instructions before beginning the next phase.

Do not automatically continue into another phase.

---

# Originally Proposed Project Structure

The initial Phases 1–5 design is preserved for historical context. The current implementation and authoritative decision contract incorporate the refinements in Phases 6–10; earlier design descriptions are not a separate live decision policy.

    btc_compounding_machine/
    │
    ├── README.md
    ├── roadmap.md
    ├── requirements.txt
    ├── config.py
    │
    ├── data/
    │   └── cache/
    │
    ├── src/
    │   ├── data_loader.py
    │   ├── trend_model.py
    │   ├── signals.py
    │   ├── portfolio.py
    │   ├── backtest.py
    │   ├── dashboard.py
    │   └── charts.py
    │
    ├── app.py
    ├── start_dashboard.bat
    │
    ├── tests/
    │   ├── test_trend_model.py
    │   ├── test_signals.py
    │   ├── test_portfolio.py
    │   ├── test_backtest.py
    │   └── test_dashboard.py
    │
    └── output/

Keep the project simple and modular.

Do not introduce unnecessary frameworks or abstractions.

### Current implementation through Phase 10

    README.md
    roadmap.md
    requirements.txt
    pytest.ini
    config.py
    run_phase1.py
    run_phase2.py
    run_phase3.py
    run_phase4.py
    run_phase10_validation.py
    app.py
    start_dashboard.bat
    data/cache/                     # ignored local BTC data cache
    data/local/                     # ignored actual portfolio database and audit
    output/                         # ignored charts and CSV reports
    src/data_loader.py
    src/trend_model.py
    src/signals.py
    src/decision.py
    src/live_portfolio.py
    src/portfolio_ui.py
    src/portfolio.py
    src/backtest.py
    src/backtest_execution.py
    src/dashboard.py
    src/charts.py
    tests/test_data_loader.py
    tests/test_trend_model.py
    tests/test_signals.py
    tests/test_portfolio.py
    tests/test_live_portfolio.py
    tests/test_backtest.py
    tests/test_backtest_execution.py
    tests/test_release_validation.py
    validation/phase10_matrix.json
    validation/phase10_stress_matrix.json
    validation/phase10_report.md
    tests/test_dashboard.py
    tests/test_charts.py

---

# Initial Default Settings

Use the following values as starting defaults:

    Asset: Bitcoin
    Ticker: BTC-USD
    Frequency: Daily

    BUY threshold: -1.5σ
    SELL threshold: +2.0σ

    BUY amount: $1,000
    SELL amount: $500

These values are defaults only.

The user must eventually be able to change:

    BUY threshold
    SELL threshold
    BUY amount
    SELL amount

The system should immediately recalculate when these values change.

---

# Mathematical Foundation

The initial model should use a long-term logarithmic Bitcoin price trend.

Conceptually:

    ln(price_t) = a + b*t + error_t

Where:

    price_t = Bitcoin price at time t
    a = regression intercept
    b = long-term trend coefficient
    t = time
    error_t = distance from trend in log space

For every date calculate:

    actual_log_price
    predicted_log_price
    trend_price
    residual
    residual_standard_deviation
    z_score

The residual is:

    residual = actual_log_price - predicted_log_price

The z-score is:

    z_score = residual / residual_standard_deviation

The z-score expresses how far Bitcoin is from its modeled long-term trend.

Example interpretation:

    -2.0σ = Bitcoin is far below trend
    -1.5σ = potential accumulation level
     0.0σ = approximately at trend
    +1.0σ = above trend
    +2.0σ = potential trimming level

The initial decision rule is:

    if z_score <= buy_threshold:
        BUY

    elif z_score >= sell_threshold:
        SELL

    else:
        HOLD

All calculations must remain visible and understandable.

Do not hide the trend calculation inside an opaque model.

---

# PHASE 1 — Bitcoin Data and Log Trend

## Objective

Build the mathematical foundation of the Compounding Machine.

Do not implement trading or portfolio logic yet.

## Historical Bitcoin Data

Retrieve daily Bitcoin price history from a reliable source.

Preferred fields:

    date
    open
    high
    low
    close
    volume

Cache historical data locally where appropriate.

Check for:

    missing values
    duplicate dates
    zero prices
    negative prices
    malformed dates
    stale data

The program should fail clearly if usable Bitcoin data cannot be obtained.

Do not silently substitute corrupted data.

---

## Time Variable

Create a numerical time variable for the regression.

For example:

    days_since_start

Document exactly how it is calculated.

---

## Log Price

Calculate:

    log_price = ln(close)

---

## Log Trend Regression

Fit the baseline model:

    log_price ~ time

Calculate:

    intercept
    slope
    predicted_log_price
    trend_price
    residual

Convert the predicted log price back into dollar terms correctly.

---

## Standard Deviation

Calculate the standard deviation of the residuals.

Then calculate:

    z_score = residual / sigma

---

## Price Bands

Calculate the corresponding Bitcoin price for:

    +2σ
    +1σ
     0σ trend
    -1σ
    -1.5σ
    -2σ

The calculations must respect the fact that the regression is performed in logarithmic space.

Do not simply add dollar amounts to the trend line.

---

## Baseline Chart

Produce a chart titled:

    BTC Price vs Log Trend

Display:

    BTC price
    Log trend
    +1σ band
    -1σ band
    +2σ band
    -2σ band

The Bitcoin price axis should use a logarithmic scale if appropriate.

The chart should capture the basic visual idea of Raoul Pal's example without copying proprietary branding.

---

## Phase 1 Tests

Verify:

- BTC data loads correctly.
- Log-price calculations are correct.
- Trend values are positive.
- Residual calculations are correct.
- Positive residuals create positive z-scores.
- Negative residuals create negative z-scores.
- Sigma bands convert correctly from log space to price space.
- The chart renders without errors.

---

## Phase 1 Completion

When Phase 1 is complete:

1. Run all Phase 1 tests.
2. Show the resulting BTC log-trend chart.
3. Report the current BTC z-score.
4. Explain the exact regression methodology used.
5. Report any assumptions or limitations.
6. Stop.

Do not begin Phase 2 automatically.

---

# PHASE 2 — BUY, SELL, and HOLD Signals

## Objective

Turn the log-trend model into a very simple decision engine.

The user should be able to specify:

    BUY threshold
    SELL threshold

Default:

    BUY = -1.5σ
    SELL = +2.0σ

---

## Signal Logic

The current state should be calculated as:

    z_score <= BUY threshold
        -> BUY

    z_score >= SELL threshold
        -> SELL

    otherwise
        -> HOLD

The application should prominently display the current state.

Examples:

    CURRENT SIGNAL: BUY

    CURRENT SIGNAL: SELL

    CURRENT SIGNAL: HOLD

---

## Threshold Crossing Events

Do not treat every day inside a BUY or SELL zone as a new transaction.

A BUY event occurs when Bitcoin crosses from outside the BUY zone into the BUY zone.

Example:

    yesterday = -1.42σ
    today = -1.53σ

    BUY EVENT

If Bitcoin remains at:

    -1.60σ
    -1.72σ
    -1.68σ

those should not automatically become additional BUY events.

Bitcoin must first leave the BUY zone and subsequently enter it again before generating another threshold-crossing BUY event.

Apply equivalent logic to SELL events.

---

## Signal History

Create a signal-event table containing:

    date
    BTC price
    trend price
    z-score
    signal
    threshold crossed

---

## Chart Markers

Add signal events to the BTC Price vs Log Trend chart.

Use:

    Green marker = BUY

    Red marker = SELL

The resulting chart should make it easy to visually inspect whether BUY events occurred during weakness and SELL events occurred during strength.

---

## Phase 2 Tests

Verify:

- BUY threshold crossings are recognized.
- SELL threshold crossings are recognized.
- HOLD is returned between thresholds.
- Repeated signals are not created simply because BTC remains inside a zone.
- Leaving and re-entering a zone creates a new event.
- Markers appear on the correct dates and prices.

---

## Phase 2 Completion

When Phase 2 is complete:

1. Run the tests.
2. Display the historical chart with BUY and SELL markers.
3. Show the current z-score.
4. Show the current signal.
5. Show the configured BUY and SELL thresholds.
6. Stop.

Do not begin Phase 3 automatically.

---

# PHASE 3 — Compounding Engine

## Objective

Implement the central idea:

    Buy weakness.
    Sell strength.
    Sell less than you buy.

The user must be able to specify exact transaction amounts.

Default:

    BUY amount = $1,000

    SELL amount = $500

The BUY and SELL amounts should not be forced to match.

The strategy intentionally permits:

    BUY amount > SELL amount

This allows the portfolio to accumulate Bitcoin over time while occasionally taking some money off the table during periods of unusually strong valuation.

---

# Portfolio State

Track:

    cash
    BTC quantity
    BTC market value
    total portfolio value
    total amount purchased
    total amount sold

Also track:

    number of BUY transactions
    number of SELL transactions
    average BUY price
    average SELL price

Keep the accounting understandable.

Do not introduce unnecessary portfolio complexity.

---

# Transaction Ledger

Each executed transaction should record:

    date
    BTC price
    trend price
    z-score
    BUY or SELL
    dollar amount
    BTC quantity
    cash after transaction
    BTC holdings after transaction
    total portfolio value

Example:

    Date: 2027-03-12
    Signal: BUY
    BTC Price: $61,400
    Z-Score: -1.53σ
    Amount: $1,000
    BTC Purchased: 0.0162866

Example SELL:

    Date: 2028-08-06
    Signal: SELL
    BTC Price: $182,600
    Z-Score: +2.04σ
    Amount: $500
    BTC Sold: 0.0027382

---

# Capital Rules

The simulation must never:

- spend more cash than is available
- sell more BTC than is owned
- produce negative BTC holdings
- produce negative cash unless a future version explicitly introduces borrowing

No margin.

No leverage.

No derivatives.

This is a spot-Bitcoin accumulation and trimming model.

---

# Phase 3 Tests

Verify:

- BUY transactions use the correct dollar amount.
- SELL transactions use the correct dollar amount.
- BTC quantity calculations are accurate.
- Cash accounting is accurate.
- BTC accounting is accurate.
- The system cannot sell BTC it does not own.
- The system cannot spend unavailable cash.
- Portfolio value is accurate after every transaction.

---

# Phase 3 Completion

When Phase 3 is complete:

1. Run all tests.
2. Display the transaction ledger.
3. Show total BTC accumulated.
4. Show total dollars used for BUY transactions.
5. Show total dollars received from SELL transactions.
6. Show current portfolio value.
7. Stop.

Do not begin Phase 4 automatically.

---

# PHASE 4 — Historical Backtest

## Objective

Determine how the Compounding Machine would have behaved historically.

The purpose is not to discover a perfect historical strategy.

The purpose is to understand:

    how frequently signals occur
    when they occur
    how much BTC accumulates
    how much BTC is trimmed
    how portfolio value changes

---

# Backtest Inputs

Allow configuration of:

    starting date
    starting cash
    starting BTC
    BUY threshold
    SELL threshold
    BUY amount
    SELL amount

Use exactly the same signal logic implemented in Phase 2.

Do not create separate backtest-only rules.

---

# Buy-and-Hold Benchmark

Include a simple Bitcoin buy-and-hold comparison.

The benchmark exists to provide context.

Compare:

    Compounding Machine
    Bitcoin Buy and Hold

Use equivalent starting capital assumptions whenever possible.

---

# Backtest Results

Report:

    ending portfolio value
    ending BTC holdings
    ending cash
    total BUY transactions
    total SELL transactions
    dollars spent buying
    dollars received selling
    average BUY price
    average SELL price
    maximum drawdown
    total return

Also show a chart comparing portfolio value over time.

Do not automatically optimize the thresholds based on historical performance.

The user should choose the thresholds.

---

# Avoid Look-Ahead Bias

Historical calculations must not use information that would have been unavailable at the time a signal occurred.

This requirement is critical.

If the trend calculation used for a historical date depends on future price observations, clearly identify that issue before treating the backtest as realistic.

The backtest must distinguish between:

    retrospective visualization

and:

    historically actionable signals

If necessary, use an expanding calculation so each historical signal uses only information available up to that date.

Correctness is more important than producing attractive historical results.

---

# Phase 4 Completion

When Phase 4 is complete:

1. Run all tests.
2. Display the historical transactions.
3. Display portfolio performance.
4. Display the buy-and-hold benchmark.
5. Report any look-ahead limitations.
6. Stop.

Do not begin Phase 5 automatically.

---

# PHASE 5 — Streamlit Compounding Machine Dashboard

## Objective

Create the actual user-facing application.

The interface should remain simple.

This is not intended to become a large market-analysis dashboard.

Its purpose is to answer:

    Is Bitcoin cheap enough to buy?

    Is Bitcoin expensive enough to sell?

    Or should I simply hold?

---

# Main Display

At the top of the dashboard prominently show:

    BTC PRICE

    LOG TREND

    CURRENT Z-SCORE

    CURRENT SIGNAL

Example:

    BTC PRICE
    $78,450

    LOG TREND
    $94,200

    CURRENT DEVIATION
    -0.83σ

    SIGNAL
    HOLD

The signal should be extremely easy to see.

---

# User Controls

Allow the user to change:

    BUY threshold
    SELL threshold
    BUY amount
    SELL amount

Example:

    BUY threshold: -1.50σ

    SELL threshold: +2.00σ

    BUY amount: $1,000

    SELL amount: $500

Changing these inputs should immediately update the relevant calculations and historical signals.

---

# Threshold Prices

Show the approximate Bitcoin prices corresponding to the selected thresholds for the current date.

Example:

    BUY LEVEL

    -1.50σ

    BTC price approximately:
    $XX,XXX

And:

    SELL LEVEL

    +2.00σ

    BTC price approximately:
    $XXX,XXX

This allows the user to understand not only the z-score but the approximate dollar price associated with the next signal level.

---

# Primary Chart

Display:

    BTC price
    Log trend
    +1σ
    -1σ
    +2σ
    -2σ
    BUY markers
    SELL markers

Also display the user's selected BUY and SELL thresholds when they differ from the standard bands.

The chart should remain visually clean.

Do not add unrelated indicators.

---

# Current Position Panel

Display:

    Current BTC price
    Current trend price
    Current z-score
    Current signal

Also display:

    Distance to BUY threshold

    Distance to SELL threshold

For example:

    Current deviation: -0.83σ

    BUY threshold: -1.50σ

    Distance to BUY: 0.67σ

This should help the user understand how close Bitcoin is to a decision point.

---

# Compounding Settings Panel

Display:

    BUY amount
    SELL amount
    BUY threshold
    SELL threshold

Make the asymmetry obvious.

Example:

    Buy weakness:
    $1,000 at -1.50σ

    Sell strength:
    $500 at +2.00σ

---

# Transaction History

Show an interactive table containing:

    date
    action
    BTC price
    z-score
    dollar amount
    BTC quantity

Keep this table simple.

---

# Portfolio Summary

Display:

    BTC holdings
    Cash
    BTC market value
    Total portfolio value
    Total dollars purchased
    Total dollars sold
    Number of BUY events
    Number of SELL events

---

# Phase 5 Completion

Phase 5 is complete when:

- The Streamlit application launches reliably.
- Current BTC data loads.
- Current trend is displayed.
- Current z-score is displayed.
- BUY/SELL/HOLD is displayed.
- BUY and SELL thresholds are editable.
- BUY and SELL amounts are editable.
- Threshold prices are shown.
- Historical signals are plotted.
- Portfolio results are shown.
- Transaction history is accessible.
- Backtest results are accessible.
- All tests pass.

At completion:

1. Run the full test suite.
2. Launch the application.
3. Verify the current calculations.
4. Summarize the finished system.
5. Stop.

---

# Final Application Philosophy

The finished application should remain intentionally boring.

It should not encourage trading.

It should not produce constant signals.

It should not contain dozens of indicators.

It should not attempt to predict Bitcoin's next move.

It should answer a much simpler question:

    Relative to Bitcoin's long-term trend,
    is Bitcoin unusually cheap,
    unusually expensive,
    or somewhere in between?

The user's rules determine what happens next.

The essential workflow is:

    WEAKNESS
        |
        v
    BUY

    NORMAL RANGE
        |
        v
    HOLD

    STRENGTH
        |
        v
    SELL

And the long-term compounding principle is:

    BUY MORE THAN YOU SELL

The intended behavior is therefore:

    buy weakness
        ->
    hold through the middle
        ->
    sell some strength
        ->
    retain the core BTC position
        ->
    wait

The application should reduce decisions rather than create them.

---

# Coding Principles

Prefer:

    simple functions
    transparent calculations
    clear variable names
    modular files
    documented assumptions
    reproducible results

Avoid:

    unnecessary indicators
    complex optimization
    machine-learning predictions
    price forecasting
    giant functions
    hidden calculations
    unnecessary dependencies
    excessive configuration

The software should be understandable enough that the user can inspect exactly why it produced BUY, SELL, or HOLD.

---

# README Requirements

Maintain README.md throughout development.

The final README should explain:

    What the BTC Compounding Machine does

    How the logarithmic trend works

    What standard deviations represent

    How BUY signals are generated

    How SELL signals are generated

    Why SELL amounts can be smaller than BUY amounts

    How the compounding process works

    How to run the Streamlit application

    How to run the tests

    Important limitations

Clearly state:

    Historical performance does not guarantee future results.

    The log trend is a mathematical model, not a law.

    Bitcoin can remain above or below modeled trend for extended periods.

    The model is intended to simplify a decision process, not predict future prices.

---

# DECISION LAYER REFINEMENT — PHASES 6–10

## Rationale and scope

The December 5, 2026 evaluation found that Phases 1–5 successfully created a transparent valuation, signal, accounting, and historical replay system, but the dashboard remains partly descriptive. Its headline BUY/SELL state represents membership in a valuation zone, not necessarily a new actionable threshold crossing. It also uses a different regression methodology from the actionable historical backtest.

The evaluation baseline was reproducible using the local cache through December 4, 2026 (excluding the potentially incomplete December 5 candle):

- All 35 existing tests passed.
- The retrospective and expanding models disagreed on 1,051 of 3,625 common daily zone classifications (29.0%).
- The retrospective chart contained 17 events over the common period, versus 33 historically actionable events.
- Under the default synthetic $1,000 cash and zero BTC starting assumptions, only 1 of 33 actionable historical events was executed; 32 were skipped.
- The default simulation ended at approximately $9,325, versus approximately $45,434 for the equivalent-capital buy-and-hold benchmark, before costs and taxes. This is evidence of a funding and opportunity-cost problem in that particular scenario, not a conclusion about optimal allocation or future performance.

These findings are based on local cached data and the then-current implementation, not independently verified market prices. Preserve the baseline for comparison, but do not require later results to match it after correcting the decision model or execution assumptions.

### Target decision contract

The application should distinguish three concepts:

1. **Valuation zone:** below the BUY threshold, between thresholds, or above the SELL threshold.
2. **Signal event:** a new, confirmed entry into the BUY or SELL zone; otherwise no event.
3. **Decision:** BUY, SELL, HOLD, or UNAVAILABLE after considering data quality, event history, and portfolio constraints.

Every decision should explain its reason, associated signal date, applicable settings, and proposed dollar amount. A BUY or SELL decision is informational and never an automatically executed order. HOLD is a valid decision to take no new action; UNAVAILABLE means the application cannot safely evaluate a decision. Missing portfolio information must not be assumed to represent sufficient capital.

Keep the original log-trend method and user-selected thresholds unless a later, explicitly authorized model change is required. Do not add price forecasting, additional indicators, automated parameter optimization, leverage, exchange integration, or automated orders.

### Sequencing

| Phase | Priority | Deliverable | Depends on |
|---|---|---|---|
| 6 | P0 | One authoritative signal engine and a decision-first interface | Phases 1–5 |
| 7 | P0 | Validated, completed-candle decisions and visible data quality | Phase 6 |
| 8 | P1 | Portfolio-aware decisions and duplicate-action prevention | Phase 7 |
| 9 | P1 | Configurable, realistic, reproducible historical replay | Phase 8 |
| 10 | P2 | Robustness evaluation and release acceptance | Phase 9 |

Apply the existing Development Rule: implement only one authorized phase, run relevant tests and the full regression suite, verify outputs, update README and roadmap status, summarize results and remaining limitations, then stop for explicit approval before proceeding. Mark a phase complete only after its acceptance criteria pass. Until Phases 6–8 are complete, the dashboard must be understood as an unvalidated advisory/research tool rather than an operational decision system.

## PHASE 6 — Authoritative signals and decision-first dashboard

### Objective

Remove the distinction between the signal methodology used by the dashboard and by the historical backtest. Ensure a prolonged BUY or SELL zone cannot be mistaken for repeated transaction opportunities.

### Work

- Extract or reuse the prior-close-only expanding model as the authoritative signal calculation shared by the dashboard and backtest; retain the 730-observation default warm-up.
- Reuse the existing inclusive threshold and entry-only crossing rules. Determine crossings using consecutive eligible model states, not just the latest classification. Preserve the first-row/no-prior-state rule and define replay start-boundary behavior explicitly.
- Create a pure, testable decision result containing the date, prior/current zone, new event if any, z-score, trend and threshold values, proposed action and amount, and an explanation.
- In the dashboard, make the new-event decision the primary display and show valuation separately. Label event candidates pending portfolio verification until Phase 8 provides the capital-aware final decision.
- Show the actionable chart and event history from the expanding model. Keep the full-history visualization available as an explicitly retrospective descriptive view; do not imply its markers are executable signals.
- Show price thresholds calculated from the same prior-only fit used for the decision as indicative levels, not guaranteed execution prices. Avoid replacing the existing transparent mathematical model.

### Acceptance criteria

- Identical eligible data, warm-up, and thresholds produce identical signal states and event dates in the dashboard and backtest.
- A fresh threshold entry produces one event; subsequent in-zone days produce HOLD/no new event; exit and re-entry produce a new event.
- Exact threshold boundaries, warm-up, earliest eligible date, replay start boundaries, and insufficient model history have defined and tested outcomes.
- Changing a current/future observation does not change the regression or historical decisions for earlier observations; the current close may change its own classification.
- The dashboard no longer presents mere zone membership as a new BUY or SELL action.
- Run the full test suite and demonstrate the dashboard and backtest using a fixed data fixture, including an in-zone day and a fresh crossing.

### Completion record — 2026-12-05

- Introduced the shared authoritative engine in `src/decision.py`; both the dashboard and replay use its expanding fit and entry-only signal events. The backtest filters events after computing crossings, retaining genuine entries on the replay start date without reissuing older events.
- The dashboard now leads with a provisional rule decision, prior/current zones, new threshold entry, amount, date, and reason. The actionable chart uses each day's prior-fit sigma; the retrospective chart is separate and descriptive only.
- Full regression suite: **61 tests passed**. Controlled Streamlit tests verified fresh BUY and SELL candidates, continuing BUY and SELL zones returning HOLD with $0 proposed, and UNAVAILABLE during warm-up. Additional tests verified chart thresholds and markers, prior-history invariance, and exact replay consistency.
- Repeated the evaluation against the unchanged local cache through December 4, 2026: all 3,625 common historical classifications and all 33 replay events matched exactly (zero disagreements). The last evaluated row was inside the BUY zone but had no new entry, so the rule decision was HOLD with a $0 proposed amount. Default replay still executed one event and skipped 32.
- This completes Phase 6, not operational readiness. Candle finality/freshness enforcement belongs to Phase 7; actual portfolio eligibility and persistent event handling belong to Phase 8. No real order execution is implemented.

## PHASE 7 — Data integrity and decision availability

### Objective

Make the authoritative decision dependent on a completed, validated daily BTC candle; fail closed when the required information is unavailable.

### Work

- Establish and document UTC daily candle boundaries. Verify provider timestamp conventions and explicitly exclude unfinished and future-dated observations from confirmed decision inputs and historical replay.
- Validate finite positive OHLC prices, sensible OHLC relationships, finite non-negative volume, unique ordered dates, and gaps in the required daily series. Do not silently fabricate missing candles or convert gaps into confirmed crossings.
- Distinguish a usable historical cache from a decision-ready latest daily close. Retain descriptive access to valid older history where useful, but prevent actionable decisions when the latest expected completed candle is missing or stale.
- Carry source, latest completed candle date, refresh timestamp, cache/fresh-data status, and availability reason into the decision panel. Ensure refreshing the dashboard cannot leave a stale actionable recommendation visible.
- Handle incomplete history, provider outage, malformed input, or unusable model variance with UNAVAILABLE and a clear reason.

### Acceptance criteria

- Before the UTC daily close, an unfinished candle cannot generate an actionable event; after a valid completed candle arrives, it can be evaluated.
- Tests cover date boundaries, future rows, gaps, nonfinite values, malformed prices, provider outage, and valid-but-stale cache fallback.
- Displayed decision timestamps and freshness information reflect the exact observations evaluated.
- An unavailable decision never proposes a transaction. Historical-only descriptive views are clearly labeled.
- Run the full suite and verify the application's available and unavailable states with controlled fixtures.

### Completion record — 2026-12-05

- The Yahoo Finance loader requests daily rows with an exclusive end at the current UTC date and retains timezone information. Daily labels must resolve to midnight UTC; current-day rows are excluded and future labels rejected. A live candidate requires a successful refresh containing the most recent expected completed candle and contiguous history from the configured start.
- Validated complete OHLCV values and candle ranges, finite prices and volumes, unique midnight date labels, and consecutive daily coverage. The shared historical model and replay reject gaps and future-dated data and exclude unfinished candles.
- Added a data-quality snapshot and refresh provenance sidecar bound to cached CSV bytes. Pre-Phase-7 cache tails without matching provenance are not assumed finalized. An outage, missing expected candle, invalid response, or stale snapshot blocks current decisions even if valid historical cache remains available for description.
- Dashboard shows source/origin, data readiness, expected and available completed dates, last successful refresh, last check, and evaluated decision timestamp in UTC. A blocked or unavailable rule has no new event and $0 proposed. Periodic checks and a manual refresh, with a date-keyed fetch cache, prevent an old candidate from surviving a UTC rollover on the next dashboard check.
- Full regression suite: **91 tests passed**. Controlled fixtures covered the exact UTC midnight boundary, partial and future candles, malformed dates, nonfinite and incoherent prices, missing days and missing expected close, cache provenance, provider outage, unusable model variance, and dashboard removal of a previously displayed candidate after rollover/refresh.
- Offline replay of the unchanged local cache as of December 5, 2026 at 22:00 UTC excluded the December 5 row and ended December 4 with the same 33 historical events. A simulated provider outage retained 4,462 older completed observations for historical description and returned UNAVAILABLE with no event and $0 proposed. The live provider was not contacted during this verification.
- Phase 7 verifies elapsed candle intervals and successful post-close provider responses, not immunity to later provider corrections. Actual portfolio authorization and durable event handling remain Phase 8 work; no order execution was introduced.

## PHASE 8 — Portfolio-aware decisions and durable audit

### Objective

Translate confirmed events into feasible, explainable, non-duplicated decisions without connecting to an exchange or executing orders.

### Work

- Add optional local inputs for available cash, current BTC holdings, configured exact-dollar BUY/SELL amounts, minimum cash reserve, and minimum BTC holdings to retain. Keep personal balances outside source control and separate from synthetic backtest balances.
- Share portfolio eligibility rules with the existing ledger wherever practical. An unaffordable or reserve-violating event produces HOLD with a specific reason; missing or invalid portfolio state prevents authorization of a trade.
- Preserve exact-dollar, spot-only semantics: no partial fills, negative balances, borrowing, or short selling. Revalidate proposed quantities and reserves against the actual manually entered fill price at confirmation.
- Show the intended strategy asymmetry; warn when the selected SELL amount is not smaller than the BUY amount rather than silently changing user settings.
- Maintain a durable local decision record with a stable event identity, evaluation timestamp, model/settings version, zone, event, decision, proposed amount, reason, and lifecycle (pending, declined, skipped/blocked, or manually confirmed). Keep confirmed transaction records distinct from proposed actions.
- Prevent a refresh or restart from turning the same event into another purchase or sale. Define how settings changes and missed or skipped events are handled: do not retroactively issue a historical event as a fresh action or automatically reissue a previously handled event. A pending record may be reconciled or declined; do not claim an order was placed.
- Implement explicit manual confirmation for recording a completed transaction, using an entered actual execution date, price, quantity and fees where applicable. Never mutate real portfolio balances merely because a suggestion was displayed.

### Acceptance criteria

- Case tests cover affordable and unaffordable BUY/SELL events, reserve floors, missing balances, no-event HOLD, and unavailable data.
- An event can be recorded and manually confirmed only once, including after a restart or settings change; declined or skipped events are not silently replayed.
- Confirmed transactions reconcile with recorded amounts, quantities, and resulting portfolio balances. Proposed actions cannot violate reserve constraints; if an actual external transaction differs from the proposal, reconcile it explicitly and flag the deviation rather than misrepresenting actual holdings. Invalid records cannot create negative balances.
- The dashboard distinguishes proposed action, funding status, and manually confirmed execution. No exchange, network execution, or automatic transfer is introduced.
- Run the full suite, demonstrate decision explanations, and test durable state round-tripping using temporary synthetic balances.

### Completion record — 2026-12-05

- Added a private, ignored local SQLite database (`data/local/portfolio.sqlite3`) for manually entered cash/BTC balances, minimum cash/core BTC floors, portfolio revisions, durable decision records and manually confirmed fills. Synthetic replay balances remain separate. The ledger and live portfolio share the spot affordability calculation; the backtest remains zero-cost with zero reserve floors in this phase.
- The dashboard applies capital and reserve checks after the Phase 7 data gate, displays final action/amount, funding explanation and audit lifecycle, and warns if SELL is not smaller than BUY. Invalid or missing balances cannot authorize an entry. Both projected reserve floors must be maintained and gross configured amounts are not partially filled.
- One opportunity per completed UTC candle is recorded with stable identity independent of settings, model/settings version, zones, event, amount, reason and evaluation timestamp. Repeated evaluations, revisions and settings changes cannot reissue a consumed candle, including holds or blocked entries. Unavailable-data observations are recorded separately. At most one pending event may exist; another eligible entry is blocked until it is resolved. Database transactions and uniqueness constraints protect concurrent dashboard sessions.
- A proposal changes no balances. The user may decline it or explicitly record an already completed external fill with actual UTC date, price, BTC quantity and USD fee. Gross USD is rounded to cents, and after-fee balances reconcile atomically. Differences from the proposal and actual reserve exceptions require explicit acknowledgment and are preserved in the audit. Negative cash/BTC is never permitted. Manual balance changes are revision-audited, and cash/BTC reconciliation is blocked while an event is pending to avoid double-counting.
- Full regression suite: **118 tests passed**. Controlled tests included affordable/unaffordable BUY and SELL, both reserve floors, missing balances, invalid amounts, unavailable data, no-event holds, later settings changes, rejected negative fills, explicitly acknowledged actual-fill deviations, restart persistence, and concurrent proposal/confirmation attempts. Streamlit fixtures initialized a temporary synthetic portfolio, recorded one feasible proposal for a newly completed candle, manually confirmed a fee-bearing external fill, reconciled balances, and verified that the same candle displayed $0 and CONFIRMED thereafter.
- Offline replay of the unchanged local cache through December 4, 2026 retained 33 signal events (one executed, 32 skipped) and the previous $9,325.44 ending value under default synthetic zero-cost assumptions. No real balance was initialized and no exchange or order execution was introduced during implementation or tests.
- Phase 8 feasibility is relative to recorded balances and the validated reference price before actual fees. Users must maintain accurate balances and report actual fills; realistic historical cost/funding assumptions and objective-aligned metrics remain Phase 9 work.

## PHASE 9 — Configurable replay, realistic execution, and objective-aligned metrics

### Objective

Make the historical evaluation representative of the actual decision rules and illuminate whether the strategy achieves its accumulation and capital-recycling objectives under stated assumptions.

### Work

- Expose starting date, starting cash, initial BTC, and reserve settings in the backtest dashboard. Keep them clearly labeled as simulation inputs, distinct from actual holdings.
- Apply the same confirmed-event and portfolio eligibility rules as the live decision workflow, while retaining next-available-open execution and rechecking feasibility at the actual modeled fill price.
- Add explicit configurable fees and spread/slippage assumptions with documented gross/net trade-amount semantics and capital accounting. Preserve a zero-cost mode for regression comparisons.
- Support optional recurring contributions only with a clearly specified schedule, contribution timing, and identical external funding flows for the comparative benchmark. Report cash flows separately from gains; do not treat deposits as investment returns.
- Retain equivalent-capital BTC buy-and-hold, and add a simple passive benchmark with equivalent initial cash/BTC allocation and funding assumptions so cash exposure is visible.
- Report starting/ending BTC and net BTC accumulated, BTC purchased/sold, cash generated from trims, cash exposure, actionable/executed/skipped counts and reasons, time with no action, ending portfolio value, return adjusted for external flows if enabled, and maximum drawdown.
- Display the skipped-event audit and capital assumptions alongside performance. Add reproducible report metadata: data cutoff, settings, cost assumptions, starting balances, and model/version identification.

### Acceptance criteria

- Baseline zero-cost simulations reconcile with ledger and daily portfolio values; cost-aware cases account for all fees, slippage, and cash/BTC transfers without negative balances.
- Strategy and benchmark begin with equivalent capital and use equivalent external contributions when enabled; reported returns account for those contributions.
- Summary metrics match underlying ledger and daily data, including zero-event scenarios, unfilled last-day events, and blocked transactions.
- User changes to simulation settings recalculate the correct results without modifying locally recorded actual portfolio balances.
- Show the default scenario and illustrative alternative starting-capital scenarios; explain their differences without selecting a hindsight-optimal configuration.
- Run the full tests and produce documented, reproducible CSV/JSON and dashboard results.

### Completion record — 2026-12-05

- Added independent simulation start/end dates, initial cash/BTC, reserve floors, fee/full-spread/adverse-slippage bps, and optional weekly or monthly funding to the dashboard and CLI. No simulation settings access or change the recorded actual portfolio. Historical replay remains available for valid older data when the current decision is unavailable.
- Preserved the shared prior-close-only, entry-only model. Eligibility is checked against both reserve floors at the signal close, then rechecked at the next completed day's open after any scheduled deposit and applying modeled execution costs. A close-blocked entry is not resurrected by a later deposit. Gross USD is fixed, fees are separate, and spread/slippage adjust prices without double charging. The ledger records charged costs, quantities, net cash changes, and before/after balances; skipped costs are hypothetical. An eligible last-day event is audited as unfilled.
- Weekly Monday or monthly first-of-month deposits arrive before open fills, strictly after the first actionable day. Full BTC buy-and-hold invests initial cash at the first actionable close and identical subsequent deposits at open, inclusive of modeled BUY costs. The matched passive benchmark retains the same starting cash/BTC and identical deposits as cash. Returns and drawdowns use a time-weighted index split at pre-deposit opening values; net gain excludes contributed capital.
- Reports show initial/ending capital and BTC, net BTC accumulated, gross BTC purchased/sold, net proceeds from trimming, cash exposure, no-trade days, actual fees/spread/slippage, signal/fill blocks and reasons, executed/unfilled events, and matched benchmark comparisons. JSON includes the exact cutoff, settings, model/replay version, and normalized input hash. The dashboard displays audits and provides CSV/JSON downloads. The CLI supports a fixed price-file input and separate output directory.
- Full regression suite: **139 tests passed**. Added deterministic accounting and fee/slippage tests, close versus fill reserve blocks, contribution date and ordering tests, deposit-adjusted return/drawdown tests, equal-funding benchmark tests, cutoff/unfilled and reconciliation tests, and controlled dashboard tests proving simulation controls do not change actual balances or manually confirmed transactions.
- Generated offline reproducible reports at `output/phase9_validation/` from the saved price snapshot through December 4, 2026. No threshold optimization or contemporary market-data retrieval was performed. Four illustrative scenarios used the same entry thresholds and exact gross trade amounts:

| Scenario | Initial capital | Contributions | Ending value | Full BTC benchmark | Matched passive | Executed / skipped |
|---|---:|---:|---:|---:|---:|---:|
| Default zero-cost, all cash | $1,000 | $0 | $9,325.44 | $45,434.39 | $1,000.00 | 1 / 32 |
| $10k all cash, zero-cost | $10,000 | $0 | $35,950.35 | $454,343.91 | $10,000.00 | 10 / 23 |
| $10k mixed cash/BTC, zero-cost | $10,000 | $0 | $190,063.91 | $454,343.91 | $232,171.96 | 17 / 16 |
| Mixed with deposits/costs/reserves | $10,000 | $11,900 | $203,168.35 | $507,483.50 | $244,071.96 | 28 / 5 |

- The last illustration uses $100 monthly deposits, 25 bps fee, 20 bps full spread, 10 bps adverse slippage, $500 cash reserve and half the starting BTC as core. Its modeled strategy execution costs were $107.94 and net BTC change was -0.54771917 BTC. These fixed examples demonstrate funding sensitivity and that more transactions do not necessarily increase BTC holdings or outperform the benchmarks; they are not recommended allocations or performance forecasts. The default scenario reproduces the prior zero-cost result and was also rerun through the CLI using the saved snapshot.
- This completes Phase 9 software and accounting checks. Chronological holdout testing, cross-regime robustness, and final readiness assessment remain Phase 10 work.

## PHASE 10 — Robustness evaluation and release acceptance

### Objective

Determine whether the refined system faithfully implements its stated rules and whether historical evidence supports its usefulness as an advisory tool. Software correctness and investment performance are distinct outcomes.

### Work

- Establish a validation matrix in advance: multiple preselected start dates and market regimes, varied starting allocations, fixed user-selected threshold scenarios, and realistic versus zero-cost assumptions. Do not optimize thresholds to maximize historical returns.
- Use chronological holdout or walk-forward evaluations with settings fixed before each evaluation period. Explicitly record data revisions and the limitation of using historical provider data rather than point-in-time archives.
- Compare accumulation, cash exposure, skipped-event rates, value, return, and drawdown against matched benchmarks. Surface both favorable and unfavorable outcomes, including prolonged periods in a zone or exhausted cash reserves.
- Assess model assumptions and sensitivity, including the starting history date, expanding-window behavior, persistent price deviations, and the fact that residual sigma does not imply a calibrated probability of reversal.
- Add end-to-end fixtures proving consistent decisions for identical historical and dashboard inputs, including missing data, boundary crossings, capital constraints, and duplicate prevention.
- Update README, roadmap and limitations; verify dashboard launch, local data/decision persistence, and reproducible reporting. Keep the interface simple and focused on the final decision and its reason.

### Acceptance criteria

- All automated tests pass, and the end-to-end dashboard/replay decision contract is verified on fixed fixtures.
- Every actionable decision traces to validated data, an entry-only event, and satisfied portfolio rules; unavailable or duplicate events cannot generate a new authorized action.
- Published evaluation results include assumptions, benchmark methodology, limitations, and both favorable and unfavorable scenarios; no claim of future returns or guaranteed compounding is made.
- The documentation distinguishes a mechanically correct strategy from a historically attractive strategy. Underperformance or unfavorable robustness findings must be reported, not hidden or optimized away.
- Produce a final readiness assessment identifying remaining risks and whether the system is suitable for user-supervised advisory use. No automated order execution is authorized by this phase.

### Completion record — 2026-12-05

- Frozen the primary 33-case matrix before running it, using the Phase 9 fixed completed input through December 4, 2026. Three chronological windows, three allocation cases, zero versus illustrative costs, matched funding and reserve cases, fixed threshold sensitivities, common-end starting dates and two alternative training origins were evaluated without outcome-driven optimization. When main endpoint BTC returns proved all positive, a separately declared six-case supplemental full-calendar-year 2018/2022 stress matrix covered net declining markets; results are reported separately.
- Every case reconciled cash, BTC, fees, raw signal dispositions and nonnegative balances. The fixed snapshot matched all 4,462 overlapping local-cache OHLCV dates; independent provider verification and point-in-time archives remain unavailable. These are retrospective chronological holdouts, not prospectively unseen data.
- The 33 main cases all lagged full BTC buy-and-hold on time-weighted return, 25 beat allocation-matched passive, 32 reduced drawdown versus full BTC, and seven reduced BTC holdings. In the six supplemental decline cases, all six lost money but reduced losses/drawdown versus full BTC; only two beat matched passive. Training-origin changes altered up to 27.96% of daily classifications, and in the 2023–2026 window neither alternate origin shared an original event date and side. Threshold rankings changed across windows. No strategy change or investment recommendation was made.
- Full regression suite: **146 tests passed**. New sequential fixtures compared daily validated dashboard rules, persistent proposal eligibility, duplicate checks, next-open failures, manual reconciliation and replay balances, including inclusive thresholds and provider outage recovery. Fixed-price CLI reproduction, controlled Streamlit rendering, concurrency/persistence and loopback headless server startup (HTTP 200 `ok`) passed.
- Recorded an additional release gate: `pip check` passed, but installed Pillow 12.3.0 and Streamlit 1.64.0 do not satisfy the declared >=13.0 and >=1.66.1 minimums. A resolver dry-run could not locate a matching Pillow distribution in the available environment; `pip_audit` is not installed, so a fresh audit was not performed. CI retains the declared dependency installation, tests and vulnerability audit, with an added dependency consistency check. Do not relax security requirements to bypass this gate.
- Full documented findings, caveats, reproduction commands, scenarios, and readiness assessment are in `validation/phase10_report.md` and `output/phase10_validation/`. Mechanical decision behavior is validated for user-supervised research/paper-monitoring in the tested environment; investment superiority and guaranteed BTC accumulation are not established. **Formal release is not cleared** until the declared environment and fresh CI security audit pass. No real portfolio balances or orders were touched.

## Refinement completion rule

Phases 6–10 complete the decision-layer refinement only when the application answers, consistently and auditably: given the established rules, latest validated completed market data, applicable event history, and known portfolio state, is a new action feasible, and why? Report whether the strategy demonstrated useful historical behavior separately from whether the software met this standard.

---

# HISTORICAL INITIAL CODEX INSTRUCTION (COMPLETED)

This initial instruction has been completed. Phases 1 through 5 are complete.

Begin with PHASE 1 only.

Do not implement trading.

Do not implement portfolio accounting.

Do not implement the Streamlit dashboard.

Do not begin later phases.

For Phase 1, complete only:

    Bitcoin historical data retrieval

    data validation

    local data caching

    time variable

    log-price calculation

    baseline logarithmic regression

    trend price calculation

    residual calculation

    residual standard deviation

    z-score calculation

    sigma price bands

    BTC Price vs Log Trend chart

    Phase 1 tests

After completing Phase 1:

1. Run the tests.
2. Display the resulting chart.
3. Report the latest BTC price.
4. Report the latest trend price.
5. Report the latest z-score.
6. Explain exactly how the trend and sigma calculations work.
7. Identify any limitations in the implementation.
8. Stop.

Wait for the user to explicitly request Phase 2.
