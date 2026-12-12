# Cycle 003 report

Research and paper only. Live trading is disabled. All config values are PROVISIONAL pending confirmation. All splits are retrospective (the full history was already known when the specs were written).

## Summary
- Researched: 891 Reddit posts from r/algotrading and r/Daytrading (4450 comments) retrieved via the cycle-1 Arctic Shift cache (no new posts this cycle, see F), 549 strategy-like posts parsed into ideas (5 near-duplicates), across 15 families.
- Markets this cycle: crypto and futures, the two markets whose locked final window had never been opened. cbi was left out because its final window was opened once in cycle 2. Each family has 25 configs. DSR N is 50 for crypto.rsi_meanrev_v2 (its 25 cycle-2 v1 trials count too) and 25 for the two new families. The pooled DSR counts every trial ever run on the market: 125 for crypto, 100 for futures.
- Tested: crypto: 2 families, 0 reached the locked final test, futures: 1 family, 0 reached the locked final test. Total parameter trials: 75.
- Survived dev gates (and so reached the final test): 0 of 3. Passed every dev and final gate: 0.
- Failed: 3 candidate(s) rejected (details in D).
- Ready for paper trading: no. No qualifying champion.
- Uncertain: Reddit rules are mostly incomplete, so each family test is our reading of a textbook version, not a copy of one author's exact rule. No new Reddit posts came in this cycle (see F). The v2 RSI grid was designed after seeing cycle-2 results, so it is not independent evidence. Split choice, costs and all risk limits are provisional.


## Cycle 3 design

- Lead family: crypto.rsi_meanrev_v2. Same entry and exit as cycle 2 (RSI below a threshold above a trend SMA, exit on RSI above 60, after 10 bars, or on a 3 ATR stop). The new grid fixes RSI at period 5 and varies the entry threshold (15 to 35) and the trend filter (SMA 50 to 250). The goal was a smoother grid and more trades than v1, which had 9 validation trades.
- Honest trial count: the v2 grid was chosen after seeing v1 results. So D2 uses N = 50 (25 v1 trials plus 25 v2 trials) and the Sharpe spread of all 50 trials. The 0.95 threshold did not change. The N = 25 figure is in the dev evaluation JSON for reference.
- Second and third families: the highest-ranked Reddit family not yet tested in each market whose grid fits the universe. That is donchian_breakout on crypto and on futures. On futures, xs_momentum ranks higher, but its top_n grid (1 to 5) repeats itself on a 4-symbol universe, so it was skipped. This rule was written into config.yaml before any trial.
- Gates, splits, costs and risk limits match cycle 2. Each cycle-3 spec carries the same gates_hash as the cycle-2 specs in its market.

## A. Discovery table

| Strategy ID | Idea | Source | Testability | Main concern | Status |
|---|---|---|---|---|---|
| RQ-1v0ov4w | (title redacted; xs_momentum) | r/algotrading/comments/1v0ov4w | 0.98 | no out-of-sample or forward evidence in text, position sizing not specified | ledger only (not tested this cycle) |
| RQ-1tiup27 | (title redacted; xs_momentum) | r/algotrading/comments/1tiup27 | 0.98 | no out-of-sample or forward evidence in text, position sizing not specified | ledger only (not tested this cycle) |
| RQ-cmoekh | (title redacted; sma_cross) | r/algotrading/comments/cmoekh | 0.98 | timeframe, market and universe | ledger only (not tested this cycle) |
| RQ-wna4h1 | (title redacted; sma_cross) | r/algotrading/comments/wna4h1 | 0.98 | position sizing not specified | ledger only (not tested this cycle) |
| RQ-sebamq | (title redacted; rsi_meanrev) | r/algotrading/comments/sebamq | 0.96 | transaction costs not mentioned, no out-of-sample or forward evidence in text | cycle tests: crypto.rsi_meanrev_v2: REJECTED |
| RQ-1suq39o | (title redacted; rsi_meanrev) | r/algotrading/comments/1suq39o | 0.96 | position sizing not specified | cycle tests: crypto.rsi_meanrev_v2: REJECTED |
| RQ-mcvqq1 | (title redacted; bollinger_meanrev) | r/Daytrading/comments/mcvqq1 | 0.94 | timeframe, market and universe | ledger only (not tested this cycle) |
| RQ-1h74yhu | (title redacted; bollinger_meanrev) | r/Daytrading/comments/1h74yhu | 0.94 | timeframe, market and universe | ledger only (not tested this cycle) |
| RQ-ye5fa3 | (title redacted; bollinger_meanrev) | r/algotrading/comments/ye5fa3 | 0.94 | timeframe, market and universe | ledger only (not tested this cycle) |
| RQ-1h3pptt | (title redacted; xs_momentum) | r/algotrading/comments/1h3pptt | 0.92 | explicit exit rule, transaction costs not mentioned | ledger only (not tested this cycle) |
| RQ-1vcn0tv | (title redacted; xs_momentum) | r/algotrading/comments/1vcn0tv | 0.92 | numeric parameters, transaction costs not mentioned | ledger only (not tested this cycle) |
| RQ-1x46igq | (title redacted; xs_momentum) | r/algotrading/comments/1x46igq | 0.92 | numeric parameters, transaction costs not mentioned | ledger only (not tested this cycle) |
| RQ-dh0qov | (title redacted; sma_cross) | r/algotrading/comments/dh0qov | 0.91 | numeric parameters, transaction costs not mentioned | ledger only (not tested this cycle) |
| RQ-dhs4xj | (title redacted; sma_cross) | r/algotrading/comments/dhs4xj | 0.91 | numeric parameters, timeframe | ledger only (not tested this cycle) |
| RQ-1u437da | (title redacted; sma_cross) | r/algotrading/comments/1u437da | 0.91 | explicit exit rule, transaction costs not mentioned | ledger only (not tested this cycle) |
| RQ-1h37hcn | (title redacted; sma_cross) | r/algotrading/comments/1h37hcn | 0.91 | numeric parameters, timeframe | ledger only (not tested this cycle) |
| RQ-1hdlp0o | (title redacted; sma_cross) | r/algotrading/comments/1hdlp0o | 0.91 | numeric parameters, timeframe | ledger only (not tested this cycle) |
| RQ-15lqxoc | (title redacted; sma_cross) | r/Daytrading/comments/15lqxoc | 0.91 | numeric parameters, timeframe | ledger only (not tested this cycle) |
| RQ-ta0y3j | (title redacted; rsi_meanrev) | r/algotrading/comments/ta0y3j | 0.90 | numeric parameters, transaction costs not mentioned | cycle tests: crypto.rsi_meanrev_v2: REJECTED |
| RQ-1xe6pvu | (title redacted; rsi_meanrev) | r/algotrading/comments/1xe6pvu | 0.90 | numeric parameters, market and universe | cycle tests: crypto.rsi_meanrev_v2: REJECTED |

Showing top 20 unique ideas by testability. Full idea ledger is kept locally and is not in this public tree (549 rows). Post votes are recorded locally but not used as evidence.

Family ranking is computed separately per market from cached ideas (same score formula as cycle 1). See each market section.

## Market: crypto

Universe: BTC-USD, ETH-USD, LTC-USD, XRP-USD, BNB-USD, ADA-USD, DOGE-USD, LINK-USD. Splits (pre-registered, same as cycle 2): train 2018-09-01 to 2021-12-31, validation 2022-01-01 to 2023-12-31, locked final test 2024-01-01 to 2026-11-09 (never opened for this market). Primary benchmark: BTC-USD buy-and-hold (zero cost), plus equal-weight of the universe. Costs: 10 bp commission and 10 bps slippage per side. Annualisation uses 365 periods per year. Aligned bars: 3288 from 2017-11-09 to 2026-11-09. Data manifest b2459dad8228a9dd (same file as cycle 2). Data flags: BTC-USD: 2 daily moves > 25% (check adjustment), ETH-USD: 5 daily moves > 25% (check adjustment), LTC-USD: 10 daily moves > 25% (check adjustment), XRP-USD: 26 daily moves > 25% (check adjustment), BNB-USD: 12 daily moves > 25% (check adjustment), ADA-USD: 17 daily moves > 25% (check adjustment), DOGE-USD: 28 daily moves > 25% (check adjustment), LINK-USD: 18 daily moves > 25% (check adjustment).

### A. Market family ranking

| Family | Ideas | Unique | Best idea score | Family score | Eligible | Chosen |
|---|---|---|---|---|---|---|
| rsi_meanrev | 24 | 24 | 0.82 | 0.89 | True | yes |
| xs_momentum | 9 | 9 | 0.78 | 0.82 | True |  |
| sma_cross | 6 | 6 | 0.77 | 0.81 | True |  |
| donchian_breakout | 8 | 8 | 0.61 | 0.66 | True | yes |
| bollinger_meanrev | 3 | 3 | 0.59 | 0.62 | True |  |
| other | 15 | 15 | 0.37 | 0.43 | False |  |
| pairs_stat_arb | 2 | 2 | 0.30 | 0.32 | False |  |
| ml_model | 5 | 5 | 0.26 | 0.30 | False |  |
| vwap_intraday | 1 | 1 | 0.25 | 0.26 | False |  |
| gap_fade | 1 | 1 | 0.19 | 0.21 | False |  |
| opening_range_breakout | 1 | 1 | 0.12 | 0.13 | False |  |
| options_strategy | 1 | 1 | 0.04 | 0.06 | False |  |

Pre-registered families for this market: crypto.rsi_meanrev_v2, crypto.donchian_breakout.

### B. Results table

Net of costs (10 bp commission + 10 bps slippage per side). Sharpe uses rf = 0, annualised with 365 periods per year. Benchmarks are zero-cost passive series.

| Version | Evaluation period | Net return | Sharpe | Max drawdown | Trades | Costs | Benchmark comparison | Main limitation |
|---|---|---|---|---|---|---|---|---|
| crypto.rsi_meanrev_v2 237d134d {"rsi_entry": 20, "trend_n": 100} | train 2018-09 to 2021-12 | 46.7% | 0.99 | -4.4% | 47 | base | BTC-USD Sharpe 1.15 / return 558.0%, EW Sharpe 1.61 |  |
| crypto.rsi_meanrev_v2 237d134d {"rsi_entry": 20, "trend_n": 100} | validation 2022-01 to 2023-12 | 0.5% | 0.07 | -4.0% | 15 | base | BTC-USD Sharpe 0.19 / return -8.7%, EW Sharpe 0.08 | failed D2_dsr, D10_beats_passive |
| crypto.donchian_breakout c687c047 {"entry_n": 40, "exit_n": 20} | train 2018-09 to 2021-12 | 1591.7% | 1.83 | -32.7% | 56 | base | BTC-USD Sharpe 1.15 / return 558.0%, EW Sharpe 1.61 |  |
| crypto.donchian_breakout c687c047 {"entry_n": 40, "exit_n": 20} | validation 2022-01 to 2023-12 | -6.3% | 0.04 | -45.4% | 40 | base | BTC-USD Sharpe 0.19 / return -8.7%, EW Sharpe 0.08 | failed D3_pbo, D5_max_dd, D8_top_trades, D10_beats_passive |

Grid summary (all trials, train / validation Sharpe at base costs) is in artifacts/cycle003/ and the trials table.

### C. Current champion

No qualifying champion in this market.

Gate results (pre-registered thresholds in config.yaml, committed before these trials):

| Family | Gate | Result | Detail |
|---|---|---|---|
| crypto.rsi_meanrev_v2 | D1_val_sharpe_positive | pass | val Sharpe 0.074 |
| crypto.rsi_meanrev_v2 | D2_dsr | FAIL | DSR 0.646 (N=50, SR0 ann 0.65, SR ann 0.75), conservative N=125: 0.218 |
| crypto.rsi_meanrev_v2 | D3_pbo | pass | PBO 0.212 |
| crypto.rsi_meanrev_v2 | D4_bootstrap_ci | pass | 95% CI [0.06, 1.23], Sharpe 0.63 |
| crypto.rsi_meanrev_v2 | D5_max_dd | pass | train -0.044, val -0.040 |
| crypto.rsi_meanrev_v2 | D6_cost_2x | pass | val Sharpe at 2x 0.007 |
| crypto.rsi_meanrev_v2 | D7_delay | pass | val Sharpe with delay 0.481 |
| crypto.rsi_meanrev_v2 | D8_top_trades | pass | PnL 4742 -> 970 after removing top 5 (62 trades) |
| crypto.rsi_meanrev_v2 | D9_neighbours | pass | median neighbour train Sharpe 0.783 vs selected 0.990 (n=8) |
| crypto.rsi_meanrev_v2 | D10_beats_passive | FAIL | val Sharpe 0.074 vs BTC-USD 0.191, EW 0.081 |
| crypto.donchian_breakout | D1_val_sharpe_positive | pass | val Sharpe 0.043 |
| crypto.donchian_breakout | D2_dsr | pass | DSR 0.993 (N=25, SR0 ann 0.28, SR ann 1.34), conservative N=125: 0.799 |
| crypto.donchian_breakout | D3_pbo | FAIL | PBO 0.574 |
| crypto.donchian_breakout | D4_bootstrap_ci | pass | 95% CI [0.44, 2.18], Sharpe 1.11 |
| crypto.donchian_breakout | D5_max_dd | FAIL | train -0.327, val -0.454 |
| crypto.donchian_breakout | D6_cost_2x | pass | val Sharpe at 2x 0.006 |
| crypto.donchian_breakout | D7_delay | pass | val Sharpe with delay 0.058 |
| crypto.donchian_breakout | D8_top_trades | FAIL | PnL 67870 -> -51782 after removing top 5 (96 trades) |
| crypto.donchian_breakout | D9_neighbours | pass | median neighbour train Sharpe 1.731 vs selected 1.830 (n=8) |
| crypto.donchian_breakout | D10_beats_passive | FAIL | val Sharpe 0.043 vs BTC-USD 0.191, EW 0.081 |

### D. Rejected candidates

- crypto.rsi_meanrev_v2 (237d134d): D2_dsr (DSR 0.646 (N=50, SR0 ann 0.65, SR ann 0.75), conservative N=125: 0.218), D10_beats_passive (val Sharpe 0.074 vs BTC-USD 0.191, EW 0.081)
  Reconsider with: a new spec version and fresh data not used here (bars after the recorded data end, or a different universe), pre-registered before testing. The locked final segment cannot be reused for this spec.
- crypto.donchian_breakout (c687c047): D3_pbo (PBO 0.574), D5_max_dd (train -0.327, val -0.454), D8_top_trades (PnL 67870 -> -51782 after removing top 5 (96 trades)), D10_beats_passive (val Sharpe 0.043 vs BTC-USD 0.191, EW 0.081)
  Reconsider with: a new spec version and fresh data not used here (bars after the recorded data end, or a different universe), pre-registered before testing. The locked final segment cannot be reused for this spec.

## Market: futures

Universe: ES=F, NQ=F, GC=F, ZN=F. Splits (pre-registered, same as cycle 2): train 2005-01-01 to 2016-12-31, validation 2017-01-01 to 2020-12-31, locked final test 2021-01-01 to 2026-11-09 (never opened for this market). Primary benchmark: ES=F buy-and-hold (zero cost), plus equal-weight of the universe. Costs: 1 bp commission and 5 bps slippage per side. Annualisation uses 252 periods per year. Aligned bars: 6540 from 2000-09-21 to 2026-11-09. Data manifest e70e84048d143b2e (same file as cycle 2). Data flags: ES=F: High below Open/Close/Low on some bars, ES=F: 10 zero-volume bars, NQ=F: High below Open/Close/Low on some bars, NQ=F: 10 zero-volume bars, GC=F: High below Open/Close/Low on some bars, GC=F: 403 zero-volume bars, ZN=F: High below Open/Close/Low on some bars, ZN=F: 10 zero-volume bars.

### A. Market family ranking

| Family | Ideas | Unique | Best idea score | Family score | Eligible | Chosen |
|---|---|---|---|---|---|---|
| sma_cross | 9 | 9 | 0.91 | 0.96 | True |  |
| bollinger_meanrev | 9 | 9 | 0.87 | 0.92 | True |  |
| rsi_meanrev | 23 | 23 | 0.83 | 0.89 | True |  |
| xs_momentum | 21 | 21 | 0.79 | 0.85 | True |  |
| donchian_breakout | 24 | 24 | 0.75 | 0.81 | True | yes |
| other | 26 | 26 | 0.51 | 0.58 | False |  |
| ml_model | 4 | 4 | 0.40 | 0.43 | False |  |
| options_strategy | 6 | 6 | 0.32 | 0.36 | False |  |
| vwap_intraday | 5 | 5 | 0.32 | 0.36 | False |  |
| pairs_stat_arb | 1 | 1 | 0.30 | 0.31 | False |  |
| gap_fade | 5 | 5 | 0.25 | 0.29 | False |  |
| macd_cross | 1 | 1 | 0.20 | 0.21 | False |  |
| volume_signal | 1 | 1 | 0.13 | 0.14 | False |  |

Pre-registered families for this market: futures.donchian_breakout.

### B. Results table

Net of costs (1 bp commission + 5 bps slippage per side). Sharpe uses rf = 0, annualised with 252 periods per year. Benchmarks are zero-cost passive series.

| Version | Evaluation period | Net return | Sharpe | Max drawdown | Trades | Costs | Benchmark comparison | Main limitation |
|---|---|---|---|---|---|---|---|---|
| futures.donchian_breakout 36d5e351 {"entry_n": 80, "exit_n": 20} | train 2005-01 to 2016-12 | 29.0% | 0.44 | -8.3% | 97 | base | ES=F Sharpe 0.36 / return 84.1%, EW Sharpe 0.69 |  |
| futures.donchian_breakout 36d5e351 {"entry_n": 80, "exit_n": 20} | validation 2017-01 to 2020-12 | 13.6% | 0.60 | -7.7% | 32 | base | ES=F Sharpe 0.74 / return 67.6%, EW Sharpe 1.30 | failed D2_dsr, D3_pbo, D4_bootstrap_ci, D10_beats_passive |

Grid summary (all trials, train / validation Sharpe at base costs) is in artifacts/cycle003/ and the trials table.

### C. Current champion

No qualifying champion in this market.

Gate results (pre-registered thresholds in config.yaml, committed before these trials):

| Family | Gate | Result | Detail |
|---|---|---|---|
| futures.donchian_breakout | D1_val_sharpe_positive | pass | val Sharpe 0.600 |
| futures.donchian_breakout | D2_dsr | FAIL | DSR 0.882 (N=25, SR0 ann 0.18, SR ann 0.48), conservative N=100: 0.403 |
| futures.donchian_breakout | D3_pbo | FAIL | PBO 0.587 |
| futures.donchian_breakout | D4_bootstrap_ci | FAIL | 95% CI [-0.01, 0.96], Sharpe 0.48 |
| futures.donchian_breakout | D5_max_dd | pass | train -0.083, val -0.077 |
| futures.donchian_breakout | D6_cost_2x | pass | val Sharpe at 2x 0.561 |
| futures.donchian_breakout | D7_delay | pass | val Sharpe with delay 0.602 |
| futures.donchian_breakout | D8_top_trades | pass | PnL 5367 -> 2594 after removing top 5 (129 trades) |
| futures.donchian_breakout | D9_neighbours | pass | median neighbour train Sharpe 0.338 vs selected 0.439 (n=8) |
| futures.donchian_breakout | D10_beats_passive | FAIL | val Sharpe 0.600 vs ES=F 0.735, EW 1.297 |

### D. Rejected candidates

- futures.donchian_breakout (36d5e351): D2_dsr (DSR 0.882 (N=25, SR0 ann 0.18, SR ann 0.48), conservative N=100: 0.403), D3_pbo (PBO 0.587), D4_bootstrap_ci (95% CI [-0.01, 0.96], Sharpe 0.48), D10_beats_passive (val Sharpe 0.600 vs ES=F 0.735, EW 1.297)
  Reconsider with: a new spec version and fresh data not used here (bars after the recorded data end, or a different universe), pre-registered before testing. The locked final segment cannot be reused for this spec.

## E. Next experiments

- Wait for fresh bars. Every split in crypto and futures has now been used for model choice at least once. A clean test needs bars after 2026-11-09 (at least 6 months) under a new spec version. Falsifiable: Sharpe above 0 and above the primary benchmark after 2x costs.
- Retire the crypto RSI dip-buy as a lead. Two spec families (50 trials) now fail D2 and D10 on crypto validation. Falsifiable re-entry test: the v2 selected config on post-2026-11-09 bars only, 1 trial.
- Decide on Reddit access. reddit.com returns HTTP 403 and API access was denied. Arctic Shift is off in config.yaml (commit 03f2f9c). Without one of them, idea discovery cannot see posts after 2026-11-09.
- Add a second daily data vendor for the futures universe to test roll artifacts. Falsifiable: Sharpe within 0.15 of the yfinance result.

## F. Audit summary

- Tools actually used: Python 3.13 venv rebuilt this cycle (backtrader 1.9.78.123, pandas 3.1.1, numpy 2.5.5, scipy 1.18.1, yfinance 1.8.0), SQLite, git. A cycle-2 trial (crypto.rsi_meanrev rsi_n 5, entry 15) was re-run first and matched the ledger exactly (train 0.9307, validation 1.211).
- Reddit access attempts: praw: skipped (REDDIT_CLIENT_ID/SECRET not set), public_json: blocked (HTTP 403 from https://old.reddit.com/r/algotrading/top.json). Arctic Shift was not tried because config.yaml disables it (arctic_shift_enabled: false).
- Reddit coverage: No new posts. The ledger still holds 891 posts, latest 2026-11-09. Family ranking was recomputed from those cached ideas and matches cycle 2.
- Data: Same price files and manifests as cycle 2 (crypto b2459dad8228a9dd, futures e70e84048d143b2e), verified by SHA256 before use. No new download.
- Total parameter trials this cycle: 75 (25 per family, 3 families)
- Final-test accesses this cycle: 0. No family passed every dev gate, so no final window was opened.
- Compute: 75 s summed over the 75 trials, a few minutes end to end.
- Posts flagged as injection-like: 4 (kept as data, never followed)
- Pre-trial peek: Before freezing, one smoke run of the v2 template printed its train trade count only (102). No Sharpe or validation number was looked at.
- Constraints: Single data vendor, Sharpe rf=0, fractional shares, close-based stops exit at next open, the 2% risk sizing is our reading, futures use yfinance continuous contracts with roll artifacts, crypto uses 365-day annualisation.
- Monitoring: None configured. No scheduler is running.

