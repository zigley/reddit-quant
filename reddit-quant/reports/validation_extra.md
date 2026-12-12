# Extra validation report (walk-forward, purged k-fold, multiple testing)

Retrospective reporting on existing train+validation trial artifacts. Not a gate. No verdict changes. No new trials. No final-window bars.

Method: inside each fold, pick the config with the best in-sample Sharpe from the family's existing 25 trial return series, then score it on the fold's test bars. Walk-forward uses 2 years in-sample, 6 months out-of-sample, rolling, 5-bar embargo. Purged k-fold uses 6 folds, purges 10 bars (the longest max hold) before each test fold and embargoes 5 bars after it.

| Cycle | Family | WF folds | WF OOS Sharpe of selected | WF share below median | Distinct picks | PKF OOS Sharpe | PKF share below median |
|---|---|---|---|---|---|---|---|
| 1 | xs_momentum | 25 | 0.12 | 0.52 | 13 | 0.63 | 0.17 |
| 1 | rsi_meanrev | 26 | -0.02 | 0.50 | 14 | 0.13 | 0.50 |
| 1 | sma_cross | 25 | 0.79 | 0.36 | 12 | 0.62 | 1.00 |
| 2 | crypto.rsi_meanrev | 6 | 0.60 | 0.33 | 4 | 0.94 | 0.00 |
| 2 | crypto.xs_momentum | 6 | 0.53 | 0.17 | 4 | 0.97 | 0.17 |
| 2 | crypto.sma_cross | 6 | 0.89 | 0.67 | 5 | 0.67 | 1.00 |
| 2 | cbi.sma_cross | 20 | 0.26 | 0.40 | 8 | 0.85 | 0.17 |
| 2 | cbi.xs_momentum | 20 | 0.16 | 0.50 | 12 | 0.15 | 0.50 |
| 2 | cbi.rsi_meanrev | 20 | -0.19 | 0.50 | 11 | 0.07 | 0.50 |
| 2 | futures.sma_cross | 27 | 0.63 | 0.44 | 12 | 0.57 | 0.67 |
| 2 | futures.bollinger_meanrev | 27 | 0.12 | 0.56 | 13 | 0.58 | 0.17 |
| 2 | futures.rsi_meanrev | 27 | 0.44 | 0.33 | 8 | 0.12 | 1.00 |
| 3 | crypto.rsi_meanrev_v2 | 6 | 0.84 | 0.17 | 5 | 1.02 | 0.17 |
| 3 | crypto.donchian_breakout | 6 | 0.86 | 0.33 | 5 | 1.16 | 0.50 |
| 3 | futures.donchian_breakout | 27 | 0.69 | 0.33 | 12 | 0.41 | 0.83 |
| 4 | crypto.bollinger_meanrev | 6 | 0.03 | 0.50 | 3 | -0.07 | 0.67 |

## Cumulative multiple-testing counter

| Cycle | Families | Trials this cycle | Cumulative all | Cumulative by market | Final windows opened |
|---|---|---|---|---|---|
| 1 | 3 | 75 | 75 | us_etf 75 | none |
| 2 | 9 | 225 | 300 | us_etf 75, cbi 75, crypto 75, futures 75 | cbi.sma_cross |
| 3 | 3 | 75 | 375 | us_etf 75, cbi 75, crypto 125, futures 100 | none |
| 4 | 1 | 25 | 400 | us_etf 75, cbi 75, crypto 150, futures 100 | none |

Under pure noise the best of N trials has an expected Sharpe that grows with sqrt(2 ln N). DSR in the gates already uses N per family. This counter shows the family-wide and market-wide totals.
