"""Engine of record for gated trials: the fast engine, with Backtrader as an automatic cross-check."""
import copy

import pytest

from rq import data as datamod
from rq import engine, fastengine, ledger, research
from rq.config import load_config, resolve_market

P = {"bb_n": 20, "bb_std": 2.5}


def _cm():
    return resolve_market(load_config(), "crypto")


def test_engine_of_record_is_fast_and_recorded(tmp_path):
    cm = _cm()
    assert research.ENGINE_OF_RECORD == "fastengine"
    params, out, path, wall, trades = research._run_one((cm, "bollinger_meanrev", P, "t", str(tmp_path), 1.0, 0))
    info = out["engine"]
    assert info["name"] == "fastengine" and info["version"] == fastengine.ENGINE_VERSION
    assert len(info["source_sha256"]) == 64
    assert out["validation"]["trades"] > 0


def test_compare_runs_flags_divergence():
    cm = _cm()
    prices = datamod.load_prices(cm, end=research.dev_end(cm))
    a = engine.run_backtest(cm, prices, "bollinger_meanrev", P, end=research.dev_end(cm))
    b = research.run_engine(cm, prices, "bollinger_meanrev", P, end=research.dev_end(cm))
    segs = {n: research.seg(cm, n) for n in research.SEGMENTS}
    assert research.compare_runs(a, b, segs, 365)["match"]
    b2 = copy.deepcopy(b)
    b2["trades"][0]["pnl"] += 1.0
    assert not research.compare_runs(a, b2, segs, 365)["match"]
    b3 = copy.deepcopy(b)
    b3["trades"] = b3["trades"][1:]
    assert not research.compare_runs(a, b3, segs, 365)["match"]


def test_crosscheck_configs_fails_loudly_and_logs(tmp_path, monkeypatch):
    cm = _cm()
    con = ledger.connect(tmp_path / "l.sqlite")
    prices = datamod.load_prices(cm, end=research.dev_end(cm))
    spec = {"family_id": "crypto.test", "spec_hash": "ab" * 32, "template": "bollinger_meanrev"}
    segs = {n: research.seg(cm, n) for n in research.SEGMENTS}
    ok = research.crosscheck_configs(cm, con, 0, spec, [P], [("base", 1.0, 0)], "test", prices,
                                     research.dev_end(cm), segs)
    assert ok["all_match"]
    real = research.run_engine

    def broken(*a, **k):
        r = real(*a, **k)
        r["trades"] = r["trades"][:-1]
        return r

    monkeypatch.setattr(research, "run_engine", broken)
    with pytest.raises(research.EngineDivergence):
        research.crosscheck_configs(cm, con, 0, spec, [P], [("base", 1.0, 0)], "test", prices,
                                    research.dev_end(cm), segs)
    rows = con.execute("SELECT result_json FROM evaluations WHERE kind='engine_crosscheck'").fetchall()
    assert len(rows) == 2   # the failed check is kept, never overwritten


def test_crosscheck_sample_is_seeded():
    grid = engine.grid_configs("bollinger_meanrev")
    a = research.crosscheck_sample(grid, "0123456789abcdef" * 4)
    assert a == research.crosscheck_sample(grid, "0123456789abcdef" * 4)
    assert len(a) == research.CROSSCHECK_SAMPLE and all(p in grid for p in a)

