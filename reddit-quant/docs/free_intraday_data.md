# Free intraday data: what exists and its limits

Checked on 2026-12-12 (MT). Only free sources that need no account were used. "Verified" means this repo downloaded or listed the data. Anything else is marked as not verified.

| Source | Markets | History | Verified | Limits |
|---|---|---|---|---|
| Binance public archive (data.binance.vision), spot klines | Crypto spot pairs, e.g. BTCUSDT, ETHUSDT | BTCUSDT 1h archive starts 2017-08. This repo cached 2019-01 to 2026-11 | Yes. 570 zips downloaded, every one checked against Binance's published sha256 | One exchange only. Exchange outages leave gaps (the largest is 10 hours on 2019-05-15). Timestamps switch from ms to us in 2025-01. Monthly files appear after the month ends |
| Binance public archive, USD-M futures klines (data/futures/um) | Crypto perpetual futures | BTCUSDT 5m monthly zips from 2020-01 to 2026-11 (83 files listed) | Listed only, not downloaded | Perps need funding-rate data for honest PnL. Funding is not modelled here |
| yfinance intraday (Yahoo) | US equities, ETFs, CME futures such as NQ=F and ES=F | 1m about the last 8 days, 2m to 90m about the last 60 days, 1h about the last 730 days | Yes, with yfinance 1.8.0 on NQ=F: 5m gave 13,502 bars from 2026-10-02, 1h gave 13,727 bars from 2024-07-22, 1m gave 9,222 bars from 2026-12-03. A request for 5m bars in 2025-01 failed with "must be within the last 60 days" | Rolling window only, so no long intraday backtest. Continuous futures with roll artifacts. Unofficial API that can change |

What this means for the Reddit ideas
- Crypto opening-range and session ideas can be backtested on years of 5m bars from Binance (tested: loader, checksums and gap report run).
- NQ and ES opening-range ideas cannot get a long free 5m or 15m history here. yfinance 1h covers about 2.4 years, which is too coarse for a 15-minute range. A forward-only record on yfinance 5m bars, saved every few weeks, is possible but slow (idea, not built).
- Paid or account-based vendors were not used and were not checked, because this run allows no sign-ups and no spending.
