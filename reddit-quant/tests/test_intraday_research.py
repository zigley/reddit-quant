"""Cycle-5 intraday adapter: rule set, DST sessions, flat overnight, and rulesim vs Backtrader on synthetic bars."""
import numpy as np
import pandas as pd
import pytest

from rq import intraday_research as IR
from rq import rules as R


def synth(days=50, seed=3, start="2023-02-20"):
    rng = np.random.default_rng(seed)
    idx = pd.date_range(start, periods=days * 288, freq="5min", tz="UTC")
    r = rng.normal(0.00003, 0.0015, len(idx))
    c = 20000 * np.exp(np.cumsum(r))
    o = np.concatenate([[c[0]], c[:-1]]) * (1 + rng.normal(0, 0.0002, len(idx)))
    h = np.maximum(o, c) * (1 + np.abs(rng.normal(0, 0.0007, len(idx))))
    l = np.minimum(o, c) * (1 - np.abs(rng.normal(0, 0.0007, len(idx))))
    return pd.DataFrame({"Open": o, "High": h, "Low": l, "Close": c, "Volume": 1.0}, index=idx)


CM = {"costs": {"commission_perc": 0.001, "slippage_perc": 0.001}, "initial_capital": 10000,
      "splits": {"train": ["2023-01-01", "2023-03-15"], "validation": ["2023-03-16", "2023-04-30"]},
      "metrics": {"trading_days": 365}}


def test_grid_and_rules():
    g = IR.grid_configs()
    assert len(g) == 25 and len({IR.ptag(p) for p in g}) == 25
    rs = IR.rule_set({"range_minutes": 15, "atr_mult": 2.0})
    assert rs["session"]["tz"] == "America/New_York"
    assert [r["type"] for r in rs["exit"]] == ["atr_trailing_stop", "session_close"]


def test_session_open_follows_dst():
    df = synth()
    s = R.session_frame(df.index, IR.SESSION)
    first = s[s["in_session"]].groupby("session_id").head(1).index
    utc_hours = {str(t.date()): (t.hour, t.minute) for t in first}
    assert utc_hours["2023-03-10"] == (14, 30)    # EST, before the 2023-03-12 switch
    assert utc_hours["2023-03-13"] == (13, 30)    # EDT


def test_flat_every_night_and_one_entry_per_session():
    bars = {"AAA": synth(seed=1), "BBB": synth(seed=2)}
    r = IR.simulate(CM, bars, {"range_minutes": 15, "atr_mult": 3.0}, keep_intraday=True)
    assert r["trades"]
    ny = "America/New_York"
    per_day = {}
    for t in r["trades"]:
        a = pd.Timestamp(t["entry_ts"]).tz_convert(ny)
        b = pd.Timestamp(t["exit_ts"]).tz_convert(ny)
        assert a.date() == b.date()
        assert (9, 30) <= (a.hour, a.minute) and (b.hour, b.minute) < (16, 0)
        k = (t["data"], a.date())
        per_day[k] = per_day.get(k, 0) + 1
    assert max(per_day.values()) == 1


@pytest.mark.parametrize("params,delay,cmult", [({"range_minutes": 5, "atr_mult": 1.5}, 0, 1.0),
                                                ({"range_minutes": 30, "atr_mult": 2.5}, 0, 2.0),
                                                ({"range_minutes": 60, "atr_mult": 3.5}, 1, 1.0)])
def test_rulesim_matches_backtrader_reference(params, delay, cmult):
    bars = {"AAA": synth(days=30, seed=5)}
    res = IR.crosscheck(CM, None, 0, {"family_id": "t", "spec_hash": "0" * 64}, [params],
                        [("v", cmult, delay)], bars, "synthetic test")
    assert res["all_match"] and res["trades_compared"] > 5


def test_divergence_is_loud(monkeypatch):
    bars = {"AAA": synth(days=20, seed=6)}
    real = IR.rulesim.simulate

    def broken(*a, **k):
        r = real(*a, **k)
        r["trades"] = r["trades"][1:]
        return r

    monkeypatch.setattr(IR.rulesim, "simulate", broken)
    with pytest.raises(IR.EngineDivergence):
        IR.crosscheck(CM, None, 0, {"family_id": "t", "spec_hash": "0" * 64}, [{"range_minutes": 15, "atr_mult": 2.0}],
                      [("v", 1.0, 0)], bars, "synthetic test")

