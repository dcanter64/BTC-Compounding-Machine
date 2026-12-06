# Phase 10 — Validation and release-readiness assessment

**Reviewed:** December 5, 2026 (America/New_York)

**Fixed completed-candle cutoff:** 2026-12-04 UTC

**Conclusion:** Rule implementation validated for supervised research/paper decision monitoring. Formal production release is **not cleared**. Historical investment superiority is **not established**.

## 1. Evaluation methodology and provenance

The primary [validation matrix](phase10_matrix.json) was frozen before its 33 runs. It used the unmodified cached Phase 9 snapshot with 4,462 consecutive completed daily candles from 2014-09-17 through 2026-12-04. Raw input SHA-256:

```
c3e6da81b1a0a8c3afc4f01f64ff17b1bbe17d630c799902bf924d57aa37aeba
```

The runner validates this digest and refuses to silently substitute another input. It used the same expanding prior-close-only regression, 730-observation warm-up, inclusive thresholds, entry-only crossings, two-stage capital checks and next-open execution as the application.

- **Primary holdouts:** three nonoverlapping chronological windows (2017–2019, 2020–2022, 2023–December 4, 2026), each with $10,000 initial equivalent capital. At each window's first actionable close, the three illustrative starting allocations were 0%, 50%, and 80% BTC by value. Each was run both at zero cost and at 25 bps fee, 20 bps full spread and 10 bps adverse slippage. No deposits or reserve floors in these 18 matched comparisons.
- **Funding sensitivity:** three mixed-allocation, cost-aware cases with $100 monthly deposits, $500 cash floor and half of initial BTC as core.
- **Threshold sensitivity:** six cost-aware mixed-allocation cases using fixed alternative bands (-1.0/+1.5 and -2.0/+2.5), compared with the existing -1.5/+2.0 default. Gross BUY $1,000 and SELL $500 were unchanged. No threshold was selected from results.
- **Entry-date sensitivity:** common-end replays starting in 2017, 2020 and 2023, with fixed mixed allocation and costs.
- **Model-origin sensitivity:** four cases changing only the training-history origin to 2016-01-01 or 2017-01-01 for the 2020–2022 and 2023–2026 windows.
- **Supplemental declining-market stress:** the main windows all had positive endpoint BTC returns despite deep drawdowns. A separate [stress matrix](phase10_stress_matrix.json) was therefore declared after the main run and before its six runs. It uses the full 2018 and 2022 calendar years with the three fixed allocations and illustrative costs. It does not replace or influence the primary matrix.

For each holdout, the strategy's rules and capital are fixed at its start, previous prices only fit each decision, and trades from before the window are not replayed. These are **retrospective chronological holdouts, not genuinely unseen prospective samples**: the full history and earlier backtests were available during project development. The matrix measures sensitivity, not statistical significance or future returns; its scenarios are correlated.

All three portfolios receive equivalent initial assets and external deposits. Full BTC buy-and-hold converts initial cash at the first actionable close and invests deposits at the corresponding open using identical modeled BUY costs. The matched passive comparator retains the initial cash/BTC allocation and holds deposits as cash. Time-weighted returns (TWR) and drawdowns use flow-adjusted daily equity; net gains exclude deposits. Actual taxes, exchange liquidity, partial fills and outages are not simulated. Cost inputs are hypothetical, not exchange quotes.

The then-current local cache matched the fixed snapshot exactly on all 4,462 overlapping OHLCV dates (zero exact or material differences). This is a comparison of two local files, not evidence that past provider revisions did not occur. Point-in-time price archives and independent price-source verification are not available. No new market data were fetched for these runs.

## 2. Primary results: strengths and weaknesses

All 33 main cases completed with nonnegative balances, reconciled cash/BTC accounting and fully accounted-for signal dispositions.

| Comparison (time-weighted return unless stated) | 18 primary cases | All 33 main cases |
|---|---:|---:|
| Beat full BTC benchmark | 0 / 18 | 0 / 33 |
| Beat matched passive benchmark | 14 / 18 | 25 / 33 |
| Smaller maximum drawdown than full BTC | 17 / 18 | 32 / 33 |
| Positive net BTC accumulation | 14 / 18 | 26 / 33 |
| Negative net BTC accumulation | 4 / 18 | 7 / 33 |

The remaining primary drawdown equaled the full BTC benchmark to numerical precision. All main cases had lower TWR than full BTC; this does not establish the strategy would underperform in every future period. Cash retention reduces market exposure and can explain lower drawdown; it is not proof of predictive alpha.

### Nine primary illustrative-cost cases

All start with $10,000 equivalent capital, with no external contributions. The underlying cached BTC endpoint return was +620.57%, +129.82%, and +172.83% in the three windows, with respective daily-close drawdowns of 83.40%, 76.63%, and 63.64%.

| Window | Initial allocation | Strategy TWR | Full BTC TWR | Matched passive TWR | Strategy max DD | Net BTC | Executed / skipped |
|---|---|---:|---:|---:|---:|---:|---:|
| 2017–2019 | Cash | +5.51% | +617.34% | 0.00% | -11.21% | +0.3553 | 2 / 8 |
| 2017–2019 | 50% BTC | +242.15% | +618.95% | +310.28% | -74.08% | -1.2231 | 10 / 0 |
| 2017–2019 | 80% BTC | +428.32% | +619.92% | +496.45% | -79.91% | -1.2231 | 10 / 0 |
| 2020–2022 | Cash | +0.30% | +128.79% | 0.00% | -56.53% | +0.3653 | 6 / 0 |
| 2020–2022 | 50% BTC | +74.41% | +129.31% | +64.91% | -74.07% | +0.2998 | 4 / 2 |
| 2020–2022 | 80% BTC | +126.74% | +129.61% | +103.86% | -75.78% | +0.1989 | 1 / 5 |
| 2023–2026 | Cash | +32.40% | +171.61% | 0.00% | -60.26% | +0.2704 | 9 / 8 |
| 2023–2026 | 50% BTC | +110.27% | +172.22% | +86.42% | -62.52% | +0.1410 | 4 / 13 |
| 2023–2026 | 80% BTC | +144.14% | +172.59% | +138.26% | -62.67% | +0.0351 | 1 / 16 |

The strategy was able to accumulate BTC in several cases, but a greater BUY dollar amount than SELL dollar amount did not guarantee BTC accumulation. In 2017–2019 the mixed and BTC-heavy cases trimmed more BTC than they accumulated. At the other extreme the cash-only 2017–2019 case had 94.83% average cash exposure and very little upside participation. Across the 18 primary case runs, 85 skip records were insufficient cash for BUY and 16 were insufficient BTC for SELL; as scenarios share signals these are counts, not independent observations.

Costs can change which transactions are feasible. For example, mixed 2020–2022 TWR increased from 70.17% zero-cost to 74.41% cost-aware, while executed trades fell from five to four. The cash-only 2023–2026 cost case also executed one fewer trade. This is a change in the realized trade path, not a positive effect of fees themselves.

### Supplemental decline-only stress

The cached 2018 and 2022 BTC endpoint returns were -72.60% and -65.30%. All six strategies lost money but had smaller losses and smaller drawdowns than the full BTC benchmark. Only two of six beat the allocation-matched passive comparator.

| Year | Initial allocation | Strategy TWR | Full BTC TWR | Matched passive TWR | Strategy max DD | Net BTC | Executed / skipped |
|---|---|---:|---:|---:|---:|---:|---:|
| 2018 | Cash | -2.35% | -72.72% | 0.00% | -3.38% | +0.2052 | 1 / 1 |
| 2018 | 50% BTC | -35.30% | -72.66% | -36.30% | -45.66% | +0.1614 | 2 / 0 |
| 2018 | 80% BTC | -57.07% | -72.62% | -58.08% | -68.09% | +0.1614 | 2 / 0 |
| 2022 | Cash | -22.59% | -65.46% | 0.00% | -25.39% | +0.1664 | 5 / 0 |
| 2022 | 50% BTC | -50.51% | -65.38% | -32.65% | -52.33% | +0.1344 | 4 / 1 |
| 2022 | 80% BTC | -56.81% | -65.33% | -52.24% | -58.34% | +0.0330 | 1 / 4 |

This is evidence of reduced exposure in these specific declining windows, not downside protection or a guarantee of smaller future losses. Buying during weakness can increase losses relative to remaining in the same passive cash allocation, as the 2022 results demonstrate.

### Funding and beginning conditions

| Holdout, mixed with funding/reserves/costs | Deposits | Ending value | Strategy TWR | Full BTC TWR | Passive TWR | Net BTC | Trades / skips |
|---|---:|---:|---:|---:|---:|---:|---:|
| 2017–2019 | $3,500 | $37,715 | +229.25% | +618.67% | +293.78% | -1.2231 | 10 / 0 |
| 2020–2022 | $3,500 | $20,021 | +72.50% | +129.18% | +69.71% | +0.3653 | 6 / 0 |
| 2023–2026 | $4,700 | $24,707 | +107.91% | +172.05% | +91.69% | +0.2290 | 9 / 8 |

Deposits and reserve assumptions change available capital and trade success; no deposits were counted as returns. The funded mixed 2023–2026 scenario executed nine entries versus four in the unfunded cost-aware mixed case, but still skipped eight.

Common-end mixed illustrative-cost replays ending 2026-12-04 had cumulative TWR of +1,792.32%, +360.85%, and +110.27% from 2017, 2020, and 2023 starts respectively, with 16/17, 4/19, and 4/13 executed/skipped events. These different-length cumulative returns are not directly comparable as annualized performance; they demonstrate sensitivity to starting period and funding composition.

### Threshold and training-history sensitivity

| Window (mixed, illustrative costs) | Default -1.5/+2.0 | Closer -1.0/+1.5 | Farther -2.0/+2.5 |
|---|---:|---:|---:|
| 2017–2019 TWR | +242.15% | +171.87% | +322.90% |
| 2020–2022 TWR | +74.41% | +93.83% | +79.27% |
| 2023–2026 TWR | +110.27% | +88.63% | +109.03% |

The relative ranking changes between windows. No alternate setting has been adopted or selected by these results.

| Window | Alternative training origin | Different classifications | Original / alternative events | Matching event dates and side |
|---|---|---:|---:|---:|
| 2020–2022 | 2016-01-01 | 48 / 1,096 (4.38%) | 6 / 4 | 1 |
| 2020–2022 | 2017-01-01 | 109 / 1,096 (9.95%) | 6 / 8 | 1 |
| 2023–2026 | 2016-01-01 | 276 / 1,434 (19.25%) | 17 / 7 | 0 |
| 2023–2026 | 2017-01-01 | 401 / 1,434 (27.96%) | 17 / 2 | 0 |

**Training origin is a material model risk.** The regression uses an exponential-in-time trend (linear log price), not a structural economic law. An expanding fit incorporates all previous observations and can remain influenced by earlier regimes; starting-history choice changes the trend, residual sigma and events. Standardized residuals are not calibrated reversal probabilities and are not a confidence interval or a price prediction. The default 2020–2022 BUY zone persisted for up to 208 consecutive days and there were no SELL-zone days in that window. The closer alternate 2023–2026 BUY zone persisted for 386 days. Entry-only discipline is intentional, but persistent deviations and exhausted cash can prevent meaningful ongoing accumulation. Do not infer that an extended zone guarantees a reversal.

## 3. Software acceptance and release environment

- The complete automated regression suite passed on the installed local environment: **146 tests passed**.
- New chronological contract fixtures compare each validated dashboard rule, durable current-candle proposal, duplicate refresh, signal/fill funding disposition and manually reconciled balances against the zero-cost historical replay. One fixture explicitly exercises an eligible close whose next-open fill must be blocked, and an unavailable provider snapshot that cannot authorize or consume an unevaluated candle. Inclusive exact BUY and SELL boundary tests and repeatable fixed-file CLI reporting passed.
- Existing controlled Streamlit tests exercise initialization, pending/confirmed records, stale and invalid data, actual-fill confirmation, simulation-only configuration, and portfolio isolation. SQLite concurrency/unique-key tests show only one proposal and actual confirmation can be recorded for the same candle by concurrent local sessions.
- Headless Streamlit launch and loopback health check returned HTTP 200 `ok`; the UI itself was executed with synthetic fixtures. No real portfolio records were created, no live market-provider refresh was performed, and no exchange orders were placed.
- Each of the 39 reports reconciled cash, BTC, nonnegative holdings and raw-entry disposition counts. The runner records package versions, matrix/input hashes, configuration and per-case report details.
- `pip check` returned no broken installed dependency relationships. However, the tested installed environment **does not satisfy two top-level requirements**:

| Dependency | Declared | Installed/tested | Release gate |
|---|---|---|---|
| Pillow | >=13.0, <14.0 | 12.3.0 | Not satisfied |
| Streamlit | >=1.66.1, <2.0 | 1.64.0 | Not satisfied |

A dependency-resolution dry-run could not find a matching Pillow distribution from the available index in this environment. No dependency installation or requirement relaxation was performed. A fresh vulnerability audit could not be run because `pip_audit` is not installed locally. GitHub's security workflow is configured to install declared requirements, run tests and the audit, and now also checks installed dependency consistency. A successful declared-environment CI run and fresh audit are **required before formal release**; a passing local functional suite is not equivalent to a clean dependency/security audit.

## 4. Readiness judgment and remaining risks

| Dimension | Result |
|---|---|
| Authoritative rule and capital accounting | Passed controlled validation |
| UTC candle safety and duplicate prevention | Passed controlled validation |
| Matched historical accounting and reports | Passed 39 scenario checks |
| Investment superiority / guaranteed accumulation | Not established; main cases underperformed full BTC and some lost BTC |
| Robustness to history origin and thresholds | Material sensitivity; not robust enough for performance claims |
| Formal production release | Not cleared: declared-env and fresh security audit outstanding |

**Scope of approval:** the application is suitable as a supervised research/paper-monitoring tool on the tested environment, subject to validated completed market data and user-maintained accurate balances. A candidate is not a live order or independently verified executable quote. It should not be relied upon as a proven investment strategy, unsupervised production system, or basis for guaranteed compounding. Public/formal release should wait until the declared dependency environment resolves, all tests pass there and the CI vulnerability audit is reviewed.

Remaining risks include revised/delayed vendor prices, no point-in-time archive, model-regime and origin instability, concentration and large daily-close drawdowns, cash depletion, assumption-dependent fill costs, taxes and unmodeled liquidity, manual balance/fill inaccuracies, and the unencrypted local SQLite file (use one local database, not independently synced copies). The main holdouts are retrospective, not independent prospective evidence.

Recommended follow-up: resolve the dependency gate without weakening security constraints; run the CI checks; then conduct genuinely forward paper-monitoring with frozen rules, an explicitly defined funding baseline and a matched passive/full-BTC comparison. Review whether the objective is BTC quantity, USD return or downside exposure before making any separately authorized model changes. No threshold optimization, exchange integration or automated orders were introduced.

## 5. Reproduction and artifacts

Run from the repository with the saved Phase 9 input file (its raw hash must match the frozen manifests):

```powershell
python run_phase10_validation.py
python run_phase10_validation.py --matrix validation/phase10_stress_matrix.json --output-dir output/phase10_validation/stress
python -m pytest -q
python -m pip check
```

- [Main scenario results](../output/phase10_validation/scenario_results.csv)
- [Supplemental stress results](../output/phase10_validation/stress/scenario_results.csv)
- [History-origin sensitivity](../output/phase10_validation/history_anchor_sensitivity.csv)
- [Skip-reason counts](../output/phase10_validation/skip_reasons.csv)
- [Input and environment provenance](../output/phase10_validation/provenance.json)
- [Dependency/environment check](../output/phase10_validation/environment_check.json)
- [Headless server log](../output/phase10_validation/dashboard_server_smoke.log)

Each scenario folder includes exact settings and metrics in backtest_summary.json, executed, skipped, unfilled and rule-event CSVs. Representative cost-aware mixed cases also include daily values. The fixed input and generated reports remain local and ignored by Git; retain the original snapshot for exact reproducibility. Do not replace it with revised data or treat any scenario as a recommended allocation.
