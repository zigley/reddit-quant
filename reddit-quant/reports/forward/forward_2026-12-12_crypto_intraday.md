# Forward (shadow) tracker, as of 2026-12-12

Pure computation on bars that arrived after each spec's freeze date and the market's data end. No orders. Informational only. Not a gate and not for picking configs. Each spec starts flat.

| Family | Cycle | Params | Forward start | Last bar | Bars | Return | Max DD | Closed trades | Open at end | Benchmark return |
|---|---|---|---|---|---|---|---|---|---|---|
| crypto_intraday.orb_ny_long | 5 | atr_mult=3.5, range_minutes=45 | 2026-12-13 | none yet | 0 | n/a | n/a | 0 | 0 | BTCUSDT n/a |

Sharpe is not shown. Under 20 daily returns it says nothing. A crypto spec needs about 180 forward bars before its forward record means much.
