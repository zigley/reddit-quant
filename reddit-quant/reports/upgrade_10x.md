# Upgrade 10x report

Branch: upgrade-10x (local, from add-apewisdom-sentiment). Nothing pushed. No PR. Research only.
Date: 2026-12-12 (MT).

Labels: tested means I ran it and the number comes from that run. Estimated means reasoning, not a measurement. Idea means not built.

## Ground rules kept
- No trades of any kind. No broker connection. live_trading stays false.
- No gate, split, cost or risk limit changed. All four pinned gate hashes still match (tested, dry-run preflight).
- No new trial cycle. No validation or final-window evaluation. No final window opened. The crypto and futures final windows are still unspent.
- Ledger untouched. ledger/ledger.sqlite has the same sha256 (4801bd24...) before and after (tested). Past reports untouched.
- Free public data only. No accounts, no keys, no paid services.

## What I built
1. Intraday data layer (rq/intraday.py). Downloads Binance public monthly klines, checks each zip against Binance's published sha256, accepts only the one expected CSV inside, stores UTC open-time bars, detects the ms to us switch in 2025, adds available_at (bar close) so as_of queries never see an unclosed bar, and reports gaps without filling them.
2. Rules v2 (rq/rules.py, rq/rulesim.py). New entry rules: close above or below MA, MA cross up, RSI below, N-bar breakout, opening-range breakout with range length, cutoff and one entry per session. New exits: MA cross down, close below MA, RSI above, ATR stop, ATR trailing stop, time stop, percent stop, percent target, session close, ORB range fail. Sessions use IANA time zones, so daylight saving is handled, and overnight sessions work. A regex extractor pulls these rules from post text and lists what is missing.
3. Fast engine (rq/fastengine.py). Same indicator formulas as Backtrader (fsum SMA, Wilder smoothing, population StdDev, RSI_Safe), same fills, slippage caps, commission, sizing and cash checks.
4. Forward (shadow) tracker (rq/forward.py). Runs each dev-evaluated frozen spec, with the config the selection rule already picked, on bars after its freeze date and the market data end. Results go to a separate append-only table in ledger/forward.sqlite. No orders.
5. Validation tools (rq/validation.py). Walk-forward and purged, embargoed k-fold splits, a fold-by-fold selection report on existing trial return series, and a cumulative multiple-testing counter. Reporting only. The gates did not change.
6. Engineering. One CLI (python -m rq). run-cycle --dry-run is a preflight that never runs trials. run-cycle without --dry-run refuses. Also a pytest suite, pinned requirements.txt, a fuller .gitignore, a pinned gate-hash registry, a static dashboard (reports/dashboard.html) and a README section.

## What I tested and measured
| Check | Result | Label |
|---|---|---|
| pytest suite | 54 passed in 12.8 s | tested |
| Fast engine vs Backtrader | 105 of 105 runs match. 7 templates, base, 2x cost and 1-bar delay, 16,262 trades compared. Same trade list in every run. Max equity relative difference 3.3e-15. Max trade PnL difference 2.5e-12 USD | tested |
| Speedup, cross-check sample | Backtrader 92.3 s, fast engine 3.7 s, 24.8x | tested |
| Speedup, full 25-config crypto Bollinger sweep with metrics | Backtrader path 21.7 s, fast engine 0.79 s, 27.5x, single process | tested |
| Ledger reproducibility | Re-ran trials 378 and 388 (cycle 4 crypto Bollinger 10/2.0 and 20/2.5) and 238 (cycle 2 futures SMA 30/200) through the existing research path. All 57 stored metrics per trial match exactly (0.0 difference). Cycle 4's val Sharpes reproduce: -0.0067 and 1.2204 | tested |
| Dry-run preflight | Passes. 4 of 4 gate hashes match, 17 of 17 spec files verify, price manifests verify, append-only triggers present, no family over budget | tested |
| Rule simulator speed | One year of synthetic 5m bars (105,120) in 0.12 s | tested |
| ORB smoke test, BTC 5m, train-only slice 2019 to 2020 | Ran end to end on 209,927 bars in 0.2 s. 344 trades. No PnL printed or looked at. Not recorded as a trial | tested |

## Data downloaded
| Data | Range | Size | Notes |
|---|---|---|---|
| BTCUSDT and ETHUSDT spot, 1h, 15m, 5m (Binance archive) | 2019-01-01 to 2026-11-30 UTC, 95 monthly files per series, 570 zips | 123.1 MB of zips (119 MB on disk), cache gitignored | All sha256 checked. 5m: 831,794 rows per symbol, 814 missing bars in 21 gaps. Largest gap 10 hours on 2019-05-15 (exchange outage). No OHLC errors |
| yfinance daily forward bars, all 36 symbols in the 4 universes | about 2026-10-15 to 2026-12-11 | 192 KB in data/forward/2026-12-12/ | Separate folder with its own manifest. data/prices/ never written |
| yfinance NQ=F intraday probe | 5m from 2026-10-02, 1h from 2024-07-22, 1m from 2026-12-03 | not saved | Checks the free limits only. See docs/free_intraday_data.md |

## Findings
- Gate hash formula drift (pre-existing). Cycle-1 us_etf specs carry gate hash 87ca9684. Today's code computes deb15bcc for us_etf because commit e3cddba (cycle 2) added primary_benchmark and trading_days to the hash input. The gate content itself is unchanged: the cycle-1 formula on today's config gives 87ca9684 exactly. The registry now records which formula each market was pinned under. No verdict changes.
- A stale test (pre-existing). tests/test_apewisdom.py still expected Arctic Shift to be off. I updated it to the approved state.
- Reddit ORB ideas are vague. Across 1,118 cached posts, 28 mention an opening range. Only 1 gives both a range length and a session. Any ORB test will need assumed settings, and those have to be pre-registered and counted as trials.
- Walk-forward report (retrospective, not evidence). Fold-level selection often picks a config that ends up below the fold median. Examples: crypto.sma_cross in 6 of 6 purged folds and futures.donchian_breakout in 5 of 6. That fits the PBO results the gates already saw. These folds overlap validation data that was already used, so the table is a diagnostic only. See reports/validation_extra.md.
- Forward tracker, first run (as of 2026-12-12). 17 specs, 16 to 31 new bars each. All 6 crypto specs stayed flat and made no trades. BTC-USD buy and hold fell 36.6% from 2026-11-11 to 2026-12-11 on yfinance closes. That is far too few bars to mean anything. The six-month clock for crypto started 2026-11-11 and 2026-11-19, so the earliest useful look is about 2027-05-19 (estimated).

## Not done, and why
- No intraday spec was frozen or trialled. That is a new cycle and needs your go-ahead.
- Rules v2 is not wired into the freeze and trial path yet. The gated path still uses the Backtrader templates. The rule simulator handles one symbol and is checked by synthetic unit tests only, with no Backtrader cross-check, because the current engine has no session logic.
- The fast engine is not the engine of record. Backtrader still runs gated trials. Switching needs your OK.
- No new stricter gates were added. None were needed for this work.
- Binance futures (perp) archives were only listed, not downloaded. Funding rates are not modelled.
- No Binance daily files for December 2026. Monthly archives run only through November.
- The forward tracker has no schedule (by design). Run python -m rq forward by hand.
- For adjusted ETFs, a dividend inside the overlap window leaves up to 0.5% overlap difference after the re-base (TLT, IEF, HYG). It is recorded per run.

## Suggested next cycle (needs your go-ahead)
Idea, not run: cycle 5 as a new market, crypto_intraday. BTCUSDT and ETHUSDT 5m bars. Long-only opening-range breakout in the New York session (09:30 to 16:00 ET).
- Exits: ATR trailing stop plus a session-close exit.
- Grid: range length 5, 10, 15, 30 and 60 minutes, times ATR trail multiple 1.5, 2.0, 2.5, 3.0 and 3.5. That is 25 configs.
- Costs: 10 bps commission plus 10 bps slippage per side, the same as daily crypto.
- Splits: the same boundaries as daily crypto (train 2019-01 to 2021-12, validation 2022-01 to 2023-12, final 2024-01 to 2026-11). Then intraday dev work never peeks at the bars behind the unspent daily crypto final window.
- Gates: D1 to D10 unchanged, under a new market gate hash pinned before trial 1.
- Work first: an intraday adapter in the research path, and pre-registering 105,120 bars per year for annualising 5m Sharpe.
- Runtime: under a minute for the full grid (estimated from the 0.2 s smoke run).

Jargon, one line: walk-forward testing picks settings on one past window, tests them on the next unseen window, then rolls ahead and repeats.
