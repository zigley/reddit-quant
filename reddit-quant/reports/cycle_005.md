# Cycle 005 report: crypto intraday NY-session opening-range breakout

Research only. No orders of any kind. Nothing here is trade advice. Labels: tested = computed by the code in this repo on the stated bars, estimated = a rough figure not run as its own test, idea = untested.

## Verdict

No strategy met the acceptance criteria. The selected config failed 9 of 10 dev gates. No config in the grid passed all 10 in the per-config screen. The locked final window was not opened (final-test accesses this cycle: 0). Status: REJECTED. Verdict: drop. (tested)

## Hypothesis

If US cash-equity traders and US-hours news move crypto, a break above the first minutes' range after the New York open might carry on for the rest of the session. A long-only ORB with an ATR trailing stop, flat by the session close, would then earn more than its costs. Falsifiable: validation Sharpe above 0 and above BTC buy-and-hold after costs, and every D1-D10 gate passes.

## Design (pre-registered and frozen before any trial)

- Spec crypto_intraday.orb_ny_long v1, spec_hash c729a24ff247f09506a72a822557de0c73384aae00d6c7e62b213fb5884f5606. File specs/crypto_intraday.orb_ny_long_v1.yaml (read-only).
- Gates: crypto_intraday gates_hash 1754b9caa12729f3055689c2f8e9276d3c2a12dba0ef44445f0135d23e2f15a3, pinned in rq/gate_registry.json before trials. Same D1-D10 and F1-F6 gates and thresholds as crypto. The hash differs from crypto only through the benchmark symbol (BTCUSDT instead of BTC-USD). Checked in code.
- Data: Binance spot 5m klines for BTCUSDT and ETHUSDT, public archive, every zip checked against Binance's sha256. Dev bars 2019-01-01 00:00:00+00:00 to 2023-12-31 23:55:00+00:00 UTC, 525,074 common bars, 0 dropped for alignment. Data manifest hash f80ffd1f6ecfcd77. Dev runs load bars only up to 2023-12-31 23:59 UTC.
- Session: 09:30 to 16:00 America/New_York, Monday to Friday, IANA zone so DST shifts are handled (tested in tests/test_intraday_research.py). US market holidays are not removed (crypto trades on them).
- Entry: long at the next 5m open after a 5m close above the opening-range high. At most one entry per symbol per session, and only while at least 2 session bars remain.
- Exits: ATR(14) trailing stop on closes (starts at entry minus atr_mult x ATR, ratchets up), or session close (signal on the second-to-last session bar, fill at the last session bar open). Flat every night.
- Grid: range_minutes 5, 15, 30, 45, 60 x atr_mult 1.5, 2.0, 2.5, 3.0, 3.5. 25 configs. Default (30, 2.5).
- Sizing: each symbol trades its own half of the 10,000 USD paper capital. A position is 50% of its sleeve, about 25% of total equity (the concentration limit). Risk to the stop is far below the 2% limit at these ATR sizes (estimated).
- Execution: signals at bar close, fills at the next bar open. Costs per fill, the same as the daily crypto cycles: 10 bps commission and 10 bps slippage per side. Binance's published regular-user spot taker fee is 0.1000%, so the commission matches it. The slippage figure is conservative for BTC and ETH (estimated). Costs are per fill, so they do not shrink with the bar length. A round trip costs about 40 bps.
- Splits: the daily crypto splits. Train 2018-09-01 to 2021-12-31 (data starts 2019-01-01), validation 2022-01-01 to 2023-12-31, locked final 2024-01-01 to 2026-11-09.
- Metrics: equity sampled at the last 5m bar of each UTC day, 365 periods per year, the same as daily crypto.
- Engine of record: rq/rulesim.py. Cross-check: an independent Backtrader version (rq/orb_bt.py).

## Engine cross-check (tested)

- seeded sample after trials, dev bars: 6 runs, all match, 5,507 trades compared, max equity relative difference 7.8e-15, max trade PnL difference 1.0e-12 USD. Configs: atr_mult-3.0_range_minutes-30, atr_mult-3.0_range_minutes-45, atr_mult-3.0_range_minutes-5.
- Before the freeze the engines were compared on synthetic random-walk bars only, so no real-bar result was seen before the spec was frozen.

## Scorecard (tested, base costs unless stated)

Selected config (highest train Sharpe, the pre-registered rule): range_minutes 45, atr_mult 3.5.

| Segment | Return | Max DD | Sharpe | Trades | Win rate | Expectancy per trade | Profit factor |
|---|---|---|---|---|---|---|---|
| Train 2019-01 to 2021-12 | -40.0% | -42.4% | -1.73 | 1037 | 31.8% | -0.19% | 0.71 |
| Validation 2022-01 to 2023-12 | -25.7% | -28.5% | -1.57 | 573 | 31.4% | -0.20% | 0.70 |
| Train + validation | -55.4% | -56.2% | -1.67 | 1610 | 31.7% | -0.19% | 0.71 |

- Validation Sharpe -1.57. BTCUSDT buy-and-hold 0.19, equal-weight BTC and ETH 0.09.
- DSR 2.50e-11 with N = 25 (needs 0.95). Pooled with all 150 earlier crypto daily trials, N = 175: 1.86e-26.
- PBO 0.0002 over 12,870 CSCV splits. Low PBO here only means the ranking of configs is stable. Every config loses money, so a stable ranking is not good news.
- Uncertainty: 95% stationary-bootstrap CI of the train+validation Sharpe is [-2.60, -0.83]. The whole interval is below zero.
- Stress, validation Sharpe: 2x costs -3.81, 3x costs -5.64, 1-bar extra delay -1.68.
- Top-5 winners removed: train+validation PnL -5,530 USD becomes -6,550 USD (1610 trades).
- Neighbours: median train Sharpe of the 5 adjacent configs -2.09 vs selected -1.73.
- Textbook default (30, 2.5): train Sharpe -2.75, validation Sharpe -2.78.
- Turnover: about 143x equity per year in validation. Cost drag is the main story. A net loss of about 0.2% per trade with about 0.4% of round-trip costs suggests a small positive gross move per trade, roughly +0.2% (estimated from the arithmetic, not tested as its own run, and not enough to pay the costs).

## Dev gates for the selected config (tested)

| Gate | Result | Detail |
|---|---|---|
| D1_val_sharpe_positive | FAIL | val Sharpe -1.570 |
| D2_dsr | FAIL | DSR 0.000 (N=25, SR0 ann 1.63, SR ann -1.67), conservative N=175: 0.000 |
| D3_pbo | pass | PBO 0.000 |
| D4_bootstrap_ci | FAIL | 95% CI [-2.60, -0.83], Sharpe -1.67 |
| D5_max_dd | FAIL | train -0.424, val -0.285 |
| D6_cost_2x | FAIL | val Sharpe at 2x -3.810 |
| D7_delay | FAIL | val Sharpe with delay -1.680 |
| D8_top_trades | FAIL | PnL -5530 -> -6550 after removing top 5 (1610 trades) |
| D9_neighbours | FAIL | median neighbour train Sharpe -2.095 vs selected -1.734 (n=5) |
| D10_beats_passive | FAIL | val Sharpe -1.570 vs BTCUSDT 0.195, EW 0.094 |

## Configs passing each gate (informational per-config screen, tested)

The gates formally apply only to the selected config. This screen applies the same per-config tests to all 25 configs so you can see that no other config would have passed either. It is not a gate and was not used for selection.

| Gate | D1 | D2 | D3 | D4 | D5 | D6 | D7 | D8 | D9 | D10 | All 10 |
|---|---|---|---|---|---|---|---|---|---|---|---|
| Configs passing (of 25) | 0 | 0 | 25 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |

D3 (PBO) is one number for the whole grid, so it passes for all 25 or for none.

| Range min | ATR mult | Train Sharpe | Val Sharpe | Dev return | Dev max DD | Dev trades | Win rate | Expectancy | Boot CI | Val Sharpe 2x cost | Val Sharpe delay | Verdict |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 5 | 1.5 | -4.72 | -4.93 | -81.5% | -81.8% | 2125 | 21.3% | -0.32% | [-6.01, -3.70] | -8.89 | -5.54 | drop |
| 5 | 2.0 | -3.45 | -3.93 | -80.1% | -80.1% | 2125 | 23.2% | -0.30% | [-4.72, -2.62] | -7.54 | -4.38 | drop |
| 5 | 2.5 | -3.10 | -3.55 | -80.4% | -80.4% | 2125 | 24.5% | -0.30% | [-4.38, -2.29] | -6.67 | -3.76 | drop |
| 5 | 3.0 | -2.54 | -3.00 | -78.6% | -78.7% | 2125 | 27.1% | -0.28% | [-3.74, -1.81] | -5.68 | -3.17 | drop |
| 5 | 3.5 | -2.23 | -2.71 | -77.4% | -77.5% | 2125 | 29.6% | -0.27% | [-3.40, -1.50] | -5.20 | -2.91 | drop |
| 15 | 1.5 | -4.32 | -4.26 | -77.2% | -77.6% | 1932 | 21.7% | -0.30% | [-5.44, -3.20] | -7.90 | -4.36 | drop |
| 15 | 2.0 | -3.21 | -3.12 | -74.6% | -74.8% | 1932 | 23.8% | -0.28% | [-4.30, -2.15] | -6.40 | -3.27 | drop |
| 15 | 2.5 | -2.75 | -2.79 | -73.9% | -74.0% | 1932 | 25.8% | -0.27% | [-3.85, -1.81] | -5.57 | -2.95 | drop |
| 15 | 3.0 | -2.16 | -2.17 | -69.7% | -69.8% | 1932 | 28.7% | -0.24% | [-3.14, -1.26] | -4.64 | -2.48 | drop |
| 15 | 3.5 | -1.88 | -2.03 | -68.1% | -68.2% | 1932 | 31.0% | -0.23% | [-2.89, -1.04] | -4.31 | -2.40 | drop |
| 30 | 1.5 | -4.13 | -4.22 | -74.0% | -74.4% | 1772 | 22.1% | -0.30% | [-5.24, -3.07] | -7.94 | -4.66 | drop |
| 30 | 2.0 | -3.28 | -3.08 | -72.4% | -72.5% | 1772 | 24.1% | -0.28% | [-4.29, -2.18] | -6.19 | -3.22 | drop |
| 30 | 2.5 | -2.75 | -2.78 | -70.7% | -70.8% | 1772 | 26.8% | -0.27% | [-3.75, -1.82] | -5.57 | -2.76 | drop |
| 30 | 3.0 | -2.35 | -2.06 | -67.5% | -67.5% | 1772 | 29.2% | -0.25% | [-3.18, -1.35] | -4.48 | -2.15 | drop |
| 30 | 3.5 | -2.09 | -1.78 | -65.1% | -65.2% | 1772 | 31.7% | -0.23% | [-2.90, -1.09] | -4.08 | -2.02 | drop |
| 45 | 1.5 | -3.14 | -4.05 | -65.1% | -65.7% | 1610 | 23.2% | -0.26% | [-4.67, -2.38] | -7.46 | -4.27 | drop |
| 45 | 2.0 | -2.95 | -2.92 | -65.5% | -66.2% | 1610 | 24.8% | -0.26% | [-4.04, -1.93] | -6.11 | -3.03 | drop |
| 45 | 2.5 | -2.55 | -2.58 | -64.0% | -64.7% | 1610 | 27.3% | -0.25% | [-3.59, -1.60] | -5.27 | -2.48 | drop |
| 45 | 3.0 | -2.07 | -1.80 | -59.0% | -59.6% | 1610 | 29.4% | -0.21% | [-2.91, -1.12] | -4.12 | -1.85 | drop |
| 45 | 3.5 | -1.73 | -1.57 | -55.4% | -56.2% | 1610 | 31.7% | -0.19% | [-2.60, -0.83] | -3.81 | -1.68 | drop |
| 60 | 1.5 | -3.47 | -3.88 | -64.8% | -64.9% | 1505 | 23.2% | -0.27% | [-4.81, -2.54] | -7.10 | -4.42 | drop |
| 60 | 2.0 | -3.27 | -2.74 | -65.0% | -65.1% | 1505 | 24.3% | -0.27% | [-4.23, -2.01] | -5.71 | -3.12 | drop |
| 60 | 2.5 | -2.92 | -2.37 | -63.5% | -63.6% | 1505 | 27.1% | -0.26% | [-3.78, -1.74] | -4.99 | -2.20 | drop |
| 60 | 3.0 | -2.40 | -1.57 | -58.3% | -58.4% | 1505 | 29.4% | -0.23% | [-3.07, -1.22] | -3.91 | -1.76 | drop |
| 60 | 3.5 | -2.09 | -1.44 | -56.3% | -56.4% | 1505 | 31.2% | -0.21% | [-2.82, -0.99] | -3.59 | -1.61 | drop |

## Final window

Not opened. No config passed every dev gate. The crypto_intraday final window (2024-01-01 to 2026-11-09) stays unspent.

## Multiple testing (tested, from the ledger)

- Cumulative dev trials: 425 in total. By market: us_etf 75, cbi 75, crypto 150, futures 100, crypto_intraday 25. Snapshot: reports/multiple_testing_cycle005.json.

## Forward tracker

The spec is now in the shadow forward tracker (rq/forward.py, intraday branch). Forward bars start 2026-12-13. Binance publishes a monthly archive after the month ends, so the first forward bars can arrive in early January 2027. First run: reports/forward/forward_2026-12-12_crypto_intraday.md (no bars yet). No scheduler is configured.

## Caveats

- Single venue (Binance spot). Slippage is a flat assumption, not modelled from order books.
- The session labels know how many session bars remain, which uses the bar calendar. A data gap near the close could shift the session-close exit by a bar. 0 bars were dropped for alignment in the dev range.
- Crypto splits were used for model choice in cycles 2 to 4 (daily). This is a new market and timeframe, but the same calendar years.
- The trials stage includes one harness fix made after the freeze and before any trial ran: the bar loader passed a tz-aware end time that the archive reader rejects. The first attempt failed before any bar was simulated (log kept at logs/cycle5_trials_attempt1_failed_before_any_trial.log). The engine code and its hash in the spec did not change.

## Jargon

- Opening-range breakout (ORB): buy when price breaks above the high of the first minutes of a session.
- PBO: the chance that the config that looked best in-sample is below the median out of sample.

## Next steps (idea)

- Drop this ORB family on crypto at these costs. If you want, a maker-only (limit order) variant could be a new, separately frozen spec. It needs a fill model for missed limit orders first.
- Wait for fresh forward bars before reading anything into the forward tracker.
