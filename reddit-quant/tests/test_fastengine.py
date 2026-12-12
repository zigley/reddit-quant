"""Fast engine vs Backtrader on real dev-segment bars (validation end and earlier only), plus indicators."""
import numpy as np
import pandas as pd
import backtrader as bt
import pytest

from rq import crosscheck, fastengine


@pytest.mark.parametrize("sample", [
    [("crypto", "bollinger_meanrev", [{"bb_n": 20, "bb_std": 2.5}])],
    [("futures", "donchian_breakout", [{"entry_n": 20, "exit_n": 10}])],
    [("crypto", "xs_momentum", [{"lookback": 21, "top_n": 1}])],
])
def test_fast_matches_backtrader(sample):
    summary, rows = crosscheck.run(sample=sample, stress=True, log=lambda *a: None)
    assert summary["matched"] == summary["runs"] == 3
    assert summary["max_equity_rel_diff"] < 1e-9
    assert all(r["trades_bt"] > 0 for r in rows)


def _bt_line(make, df):
    out = {}

    class S(bt.Strategy):
        def __init__(self):
            self.ind = make(self.data)

        def next(self):
            out[len(self.data) - 1] = float(self.ind[0])

    c = bt.Cerebro(stdstats=False)
    c.adddata(bt.feeds.PandasData(dataname=df, openinterest=None))
    c.addstrategy(S)
    c.run(runonce=True, preload=True)
    return out


def test_indicators_match_backtrader_formulas():
    rng = np.random.default_rng(7)
    close = 100 * np.exp(np.cumsum(rng.normal(0, 0.02, 400)))
    hi = close * (1 + rng.uniform(0, 0.01, 400))
    lo = close * (1 - rng.uniform(0, 0.01, 400))
    op = np.concatenate([[close[0]], close[:-1]])
    df = pd.DataFrame({"open": op, "high": np.maximum(hi, op), "low": np.minimum(lo, op), "close": close, "volume": 1.0},
                      index=pd.date_range("2020-01-01", periods=400, freq="D"))
    cases = [
        (lambda d: bt.indicators.ATR(d, period=14), fastengine.atr(df.high, df.low, df.close, 14)),
        (lambda d: bt.indicators.RSI_Safe(d.close, period=5), fastengine.rsi_safe(df.close, 5)),
        (lambda d: bt.indicators.SMA(d.close, period=50), fastengine.sma(df.close, 50)),
        (lambda d: bt.indicators.BollingerBands(d.close, period=20, devfactor=2.0).lines.bot,
         fastengine.bollinger(df.close, 20, 2.0)[2]),
    ]
    for make, ours in cases:
        got = _bt_line(make, df)
        for i, v in got.items():
            assert ours[i] == pytest.approx(v, rel=1e-12, abs=1e-12)
