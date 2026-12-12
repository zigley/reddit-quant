# Cycle 004 report

Research and paper only. Live trading is disabled. All config values are PROVISIONAL pending confirmation. All splits are retrospective (the full history was already known when the specs were written).

## Summary
- Researched: 1118 Reddit posts from r/algotrading and r/Daytrading (7141 comments) retrieved via Arctic Shift (cycle-1 cache plus the 2026-11-18 pull, no new pull this cycle, see F), 637 strategy-like posts parsed into ideas (11 near-duplicates), across 15 families.
- Market this cycle: crypto only, one family with 25 configs. The crypto locked final window had never been opened. The D2 gate uses N = 25 because the grid is the unchanged cycle-1 template. The pooled DSR counts every crypto trial ever run, 150 in total, because the family was picked after five crypto families failed.
- Tested: crypto: 1 family, 0 reached the locked final test. Total parameter trials: 25.
- Survived dev gates (and so reached the final test): 0 of 1. Passed every dev and final gate: 0.
- Failed: 1 candidate(s) rejected (details in D).
- Ready for paper trading: no. No qualifying champion.
- Uncertain: Reddit rules are mostly incomplete, so the family test is our reading of a textbook Bollinger dip-buy, not a copy of one author's exact rule. Crypto splits have been used for model choice in cycles 2 and 3. Split choice, costs and all risk limits are provisional.


## Cycle 4 design

- The operator approved this cycle on 2026-11-18 at 10:02 AM MT: run cycle 4 now with Bollinger dip-buying on crypto.
- Family: crypto.bollinger_meanrev. Buy when the close drops below the lower Bollinger band while the close is above the 200-day SMA. Sell when the close gets back above the middle band, after 10 bars, or on a close below entry minus 3 ATR(14). Orders fill at the next open.
- Grid: band length 10, 15, 20, 25 or 30 days, times band width 1.5, 2.0, 2.5, 3.0 or 3.5 standard deviations. This is the same template and grid the code has had since cycle 1. Nothing was tuned on crypto results.
- Why this family: it is the last untested eligible family in the crypto ranking. The ranking uses the cached posts plus the 2026-11-18 Arctic Shift pull. That pull added no new Bollinger ideas that match crypto.
- Trial count: D2 uses N = 25, as the config states. The choice of family came after five crypto families failed, so the report also shows the pooled DSR with every crypto trial ever run (N = 150).
- Gates, splits, costs and risk limits match cycles 2 and 3. The spec carries the same crypto gates_hash.

## A. Discovery table

| Strategy ID | Idea | Source | Testability | Main concern | Status |
|---|---|---|---|---|---|
| RQ-1v0ov4w | (title redacted; xs_momentum) | r/algotrading/comments/1v0ov4w | 0.98 | no out-of-sample or forward evidence in text, position sizing not specified | ledger only (not tested this cycle) |
| RQ-1tiup27 | (title redacted; xs_momentum) | r/algotrading/comments/1tiup27 | 0.98 | no out-of-sample or forward evidence in text, position sizing not specified | ledger only (not tested this cycle) |
| RQ-cmoekh | (title redacted; sma_cross) | r/algotrading/comments/cmoekh | 0.98 | timeframe, market and universe | ledger only (not tested this cycle) |
| RQ-wna4h1 | (title redacted; sma_cross) | r/algotrading/comments/wna4h1 | 0.98 | position sizing not specified | ledger only (not tested this cycle) |
| RQ-sebamq | (title redacted; rsi_meanrev) | r/algotrading/comments/sebamq | 0.96 | transaction costs not mentioned, no out-of-sample or forward evidence in text | ledger only (not tested this cycle) |
| RQ-1suq39o | (title redacted; rsi_meanrev) | r/algotrading/comments/1suq39o | 0.96 | position sizing not specified | ledger only (not tested this cycle) |
| RQ-mcvqq1 | (title redacted; bollinger_meanrev) | r/Daytrading/comments/mcvqq1 | 0.94 | timeframe, market and universe | cycle tests: crypto.bollinger_meanrev: REJECTED |
| RQ-1h74yhu | (title redacted; bollinger_meanrev) | r/Daytrading/comments/1h74yhu | 0.94 | timeframe, market and universe | cycle tests: crypto.bollinger_meanrev: REJECTED |
| RQ-ye5fa3 | (title redacted; bollinger_meanrev) | r/algotrading/comments/ye5fa3 | 0.94 | timeframe, market and universe | cycle tests: crypto.bollinger_meanrev: REJECTED |
| RQ-1h3pptt | (title redacted; xs_momentum) | r/algotrading/comments/1h3pptt | 0.92 | explicit exit rule, transaction costs not mentioned | ledger only (not tested this cycle) |
| RQ-1vcn0tv | (title redacted; xs_momentum) | r/algotrading/comments/1vcn0tv | 0.92 | numeric parameters, transaction costs not mentioned | ledger only (not tested this cycle) |
| RQ-1x46igq | (title redacted; xs_momentum) | r/algotrading/comments/1x46igq | 0.92 | numeric parameters, transaction costs not mentioned | ledger only (not tested this cycle) |
| RQ-dh0qov | (title redacted; sma_cross) | r/algotrading/comments/dh0qov | 0.91 | numeric parameters, transaction costs not mentioned | ledger only (not tested this cycle) |
| RQ-dhs4xj | (title redacted; sma_cross) | r/algotrading/comments/dhs4xj | 0.91 | numeric parameters, timeframe | ledger only (not tested this cycle) |
| RQ-1u437da | (title redacted; sma_cross) | r/algotrading/comments/1u437da | 0.91 | explicit exit rule, transaction costs not mentioned | ledger only (not tested this cycle) |
| RQ-1h37hcn | (title redacted; sma_cross) | r/algotrading/comments/1h37hcn | 0.91 | numeric parameters, timeframe | ledger only (not tested this cycle) |
| RQ-1hdlp0o | (title redacted; sma_cross) | r/algotrading/comments/1hdlp0o | 0.91 | numeric parameters, timeframe | ledger only (not tested this cycle) |
| RQ-15lqxoc | (title redacted; sma_cross) | r/Daytrading/comments/15lqxoc | 0.91 | numeric parameters, timeframe | ledger only (not tested this cycle) |
| RQ-ta0y3j | (title redacted; rsi_meanrev) | r/algotrading/comments/ta0y3j | 0.90 | numeric parameters, transaction costs not mentioned | ledger only (not tested this cycle) |
| RQ-1xe6pvu | (title redacted; rsi_meanrev) | r/algotrading/comments/1xe6pvu | 0.90 | numeric parameters, market and universe | ledger only (not tested this cycle) |

Showing top 20 unique ideas by testability. Full idea ledger is kept locally and is not in this public tree (637 rows). Post votes are recorded locally but not used as evidence.

Family ranking is computed separately per market from cached ideas (same score formula as cycle 1). See each market section.

## Market: crypto

Universe: BTC-USD, ETH-USD, LTC-USD, XRP-USD, BNB-USD, ADA-USD, DOGE-USD, LINK-USD. Splits (pre-registered, same as cycles 2 and 3): train 2018-09-01 to 2021-12-31, validation 2022-01-01 to 2023-12-31, locked final test 2024-01-01 to 2026-11-09 (never opened before this cycle). Primary benchmark: BTC-USD buy-and-hold (zero cost), plus equal-weight of the universe. Costs: 10 bp commission and 10 bps slippage per side. Annualisation uses 365 periods per year. Aligned bars: 3288 from 2017-11-09 to 2026-11-09. Data manifest b2459dad8228a9dd (same file as cycles 2 and 3). Data flags: BTC-USD: 2 daily moves > 25% (check adjustment), ETH-USD: 5 daily moves > 25% (check adjustment), LTC-USD: 10 daily moves > 25% (check adjustment), XRP-USD: 26 daily moves > 25% (check adjustment), BNB-USD: 12 daily moves > 25% (check adjustment), ADA-USD: 17 daily moves > 25% (check adjustment), DOGE-USD: 28 daily moves > 25% (check adjustment), LINK-USD: 18 daily moves > 25% (check adjustment).

### A. Market family ranking

| Family | Ideas | Unique | Best idea score | Family score | Eligible | Chosen |
|---|---|---|---|---|---|---|
| rsi_meanrev | 25 | 25 | 0.82 | 0.89 | True |  |
| xs_momentum | 9 | 9 | 0.78 | 0.82 | True |  |
| sma_cross | 7 | 7 | 0.77 | 0.81 | True |  |
| donchian_breakout | 10 | 10 | 0.61 | 0.66 | True |  |
| bollinger_meanrev | 3 | 3 | 0.59 | 0.62 | True | yes |
| other | 24 | 24 | 0.37 | 0.44 | False |  |
| pairs_stat_arb | 2 | 2 | 0.30 | 0.32 | False |  |
| ml_model | 5 | 5 | 0.26 | 0.30 | False |  |
| vwap_intraday | 1 | 1 | 0.25 | 0.26 | False |  |
| gap_fade | 2 | 2 | 0.19 | 0.22 | False |  |
| opening_range_breakout | 1 | 1 | 0.12 | 0.13 | False |  |
| options_strategy | 1 | 1 | 0.04 | 0.06 | False |  |

Pre-registered families for this market: crypto.bollinger_meanrev.

### B. Results table

Net of costs (10 bp commission + 10 bps slippage per side). Sharpe uses rf = 0, annualised with 365 periods per year. Benchmarks are zero-cost passive series.

| Version | Evaluation period | Net return | Sharpe | Max drawdown | Trades | Costs | Benchmark comparison | Main limitation |
|---|---|---|---|---|---|---|---|---|
| crypto.bollinger_meanrev e0c220b2 {"bb_n": 10, "bb_std": 2.0} | train 2018-09 to 2021-12 | 39.3% | 0.74 | -15.0% | 114 | base | BTC-USD Sharpe 1.15 / return 558.0%, EW Sharpe 1.61 |  |
| crypto.bollinger_meanrev e0c220b2 {"bb_n": 10, "bb_std": 2.0} | validation 2022-01 to 2023-12 | -0.7% | -0.01 | -9.8% | 40 | base | BTC-USD Sharpe 0.19 / return -8.7%, EW Sharpe 0.08 | failed D1_val_sharpe_positive, D2_dsr, D4_bootstrap_ci, D6_cost_2x, D10_beats_passive |

Grid summary (all trials, train / validation Sharpe at base costs) is in artifacts/cycle004/ and the trials table.

### C. Current champion

No qualifying champion in this market.

Gate results (pre-registered thresholds in config.yaml, committed before these trials):

| Family | Gate | Result | Detail |
|---|---|---|---|
| crypto.bollinger_meanrev | D1_val_sharpe_positive | FAIL | val Sharpe -0.007 |
| crypto.bollinger_meanrev | D2_dsr | FAIL | DSR 0.453 (N=25, SR0 ann 0.58, SR ann 0.54), conservative N=150: 0.055 |
| crypto.bollinger_meanrev | D3_pbo | pass | PBO 0.441 |
| crypto.bollinger_meanrev | D4_bootstrap_ci | FAIL | 95% CI [-0.34, 1.18], Sharpe 0.45 |
| crypto.bollinger_meanrev | D5_max_dd | pass | train -0.150, val -0.098 |
| crypto.bollinger_meanrev | D6_cost_2x | FAIL | val Sharpe at 2x -0.157 |
| crypto.bollinger_meanrev | D7_delay | pass | val Sharpe with delay 0.169 |
| crypto.bollinger_meanrev | D8_top_trades | pass | PnL 3836 -> 145 after removing top 5 (154 trades) |
| crypto.bollinger_meanrev | D9_neighbours | pass | median neighbour train Sharpe 0.424 vs selected 0.745 (n=5) |
| crypto.bollinger_meanrev | D10_beats_passive | FAIL | val Sharpe -0.007 vs BTC-USD 0.191, EW 0.081 |

### D. Rejected candidates

- crypto.bollinger_meanrev (e0c220b2): D1_val_sharpe_positive (val Sharpe -0.007), D2_dsr (DSR 0.453 (N=25, SR0 ann 0.58, SR ann 0.54), conservative N=150: 0.055), D4_bootstrap_ci (95% CI [-0.34, 1.18], Sharpe 0.45), D6_cost_2x (val Sharpe at 2x -0.157), D10_beats_passive (val Sharpe -0.007 vs BTC-USD 0.191, EW 0.081)
  Reconsider with: a new spec version and fresh data not used here (bars after the recorded data end, or a different universe), pre-registered before testing. The locked final segment cannot be reused for this spec.

## E. Next experiments

- Wait for fresh crypto bars. Every crypto split has now been used for model choice in three cycles. A clean test needs bars after 2026-11-09 (at least 6 months) under a new spec version. Falsifiable: Sharpe above 0 and above BTC buy-and-hold after 2x costs.
- Extend the rule parser so it can read regime-based exits (for example, exit when a trend or volatility filter flips). Several new posts describe that idea and no current template covers it.
- Add a second daily data vendor for crypto to check data-source sensitivity. Falsifiable: Sharpe within 0.15 of the yfinance result.

## F. Audit summary

- Tools actually used: Python 3.13 venv (backtrader 1.9.78.123, pandas 3.1.1, numpy 2.5.5, scipy 1.18.1, yfinance 1.8.0), SQLite, git.
- Reddit access: No new pull this cycle. Ideas come from the ledger: the cycle-1 Arctic Shift cache plus the 2026-11-18 Arctic Shift pull (1,117 posts from 2026-11-09 to 2026-11-18, 227 kept, 88 new ideas). The operator re-enabled Arctic Shift on 2026-11-18. Details in artifacts/discovery_20261118/summary.json.
- Data: Same crypto price files and manifest as cycles 2 and 3 (b2459dad8228a9dd), verified by SHA256 before use. No new download.
- Total parameter trials this cycle: 25 (25 configs, 1 family)
- Final-test accesses this cycle: 0. The family did not pass every dev gate, so the final window stayed closed.
- Compute: 26 s summed over the 25 trials, a few minutes end to end.
- Posts flagged as injection-like: 4 (kept as data, never followed)
- Pre-trial peek: None. No backtest of this family ran on crypto before the spec was frozen.
- Constraints: Single data vendor, Sharpe rf=0, fractional shares, close-based stops exit at next open, the 2% risk sizing is our reading, crypto uses 365-day annualisation.
- Monitoring: None configured. No scheduler is running.

