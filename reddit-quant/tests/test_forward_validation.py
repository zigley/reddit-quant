"""Forward tracker and validation helpers. Synthetic data, temp databases. No network."""
import sqlite3
import subprocess
import sys

import numpy as np
import pandas as pd
import pytest

from rq import fastengine, forward, validation
from rq.config import ROOT, load_config, resolve_market


def synth_prices(n=500, syms=("AAA", "BBB"), seed=1):
    rng = np.random.default_rng(seed)
    idx = pd.date_range("2020-01-01", periods=n, freq="D")
    out = {}
    for k, s in enumerate(syms):
        c = 100 * np.exp(np.cumsum(rng.normal(0.0005, 0.02, n)))
        o = np.concatenate([[c[0]], c[:-1]])
        out[s] = pd.DataFrame({"Open": o, "High": np.maximum(o, c) * 1.005, "Low": np.minimum(o, c) * 0.995,
                               "Close": c, "Volume": 1.0}, index=idx)
    return out


def test_forward_table_is_append_only(tmp_path):
    con = forward.connect(tmp_path / "f.sqlite")
    con.execute("INSERT INTO forward_runs(as_of, spec_hash) VALUES('2026-12-12', 'x')")
    con.commit()
    with pytest.raises(sqlite3.IntegrityError):
        con.execute("UPDATE forward_runs SET spec_hash='y'")
    with pytest.raises(sqlite3.IntegrityError):
        con.execute("DELETE FROM forward_runs")


def test_trade_start_means_no_orders_or_equity_before_it():
    cm = resolve_market(load_config(), "crypto")
    prices = synth_prices()
    ts = prices["AAA"].index[400]
    r = fastengine.run_backtest_fast(cm, prices, "donchian_breakout", {"entry_n": 20, "exit_n": 10}, trade_start=ts)
    assert r["equity"].index[0] == ts
    assert all(pd.Timestamp(o["date"]) > ts for o in r["orders"])
    assert r["equity"].iloc[0] == cm["initial_capital"]
    full = fastengine.run_backtest_fast(cm, prices, "donchian_breakout", {"entry_n": 20, "exit_n": 10})
    assert any(pd.Timestamp(o["date"]) <= ts for o in full["orders"])   # the same rule did trade earlier


def test_splice_rebases_and_drops_nothing_new(monkeypatch):
    cm = resolve_market(load_config(), "crypto")
    cm = dict(cm, data=dict(cm["data"], end="2021-03-01"))
    stored = {s: df.loc[:"2021-03-01"] for s, df in synth_prices(syms=("A", "B")).items()}
    fresh = {}
    for s, df in synth_prices(syms=("A", "B")).items():
        f = df.loc["2021-02-01":].copy()
        f.loc[:, ["Open", "High", "Low", "Close"]] *= 0.98          # as if a dividend re-based history
        fresh[s] = f
    monkeypatch.setattr(forward.datamod, "load_prices", lambda cm_, end=None: stored)
    out, info = forward.splice(cm, fresh)
    assert info["A"]["rebase_ratio"] == pytest.approx(0.98)
    assert info["A"]["overlap_max_rel_diff_after_rebase"] < 1e-12
    assert out["A"].index[-1] == fresh["A"].index[-1]
    assert len(out["A"]) == forward.WARMUP_BARS + info["A"]["new_bars"]


def test_walk_forward_and_purged_kfold_have_no_overlap():
    for tr, te in validation.walk_forward_splits(1000, 300, 100, embargo=5):
        assert tr.max() + 5 < te.min() + 1 and len(te) == 100
    for tr, te in validation.purged_kfold(600, 6, label_horizon=10, embargo=5):
        s = set(tr)
        assert not s & set(te)
        assert not s & set(range(te.min() - 10, te.min()))         # purged before the fold
        assert not s & set(range(te.max() + 1, te.max() + 6))      # embargo after the fold


def test_wf_selection_on_noise_is_not_better_than_median():
    rng = np.random.default_rng(3)
    idx = pd.date_range("2010-01-01", periods=2000, freq="B")
    mat = pd.DataFrame(rng.normal(0, 0.01, (2000, 25)), index=idx)
    res = validation.wf_selection(mat, validation.walk_forward_splits(2000, 504, 126, embargo=5))
    assert 0.2 <= res["share_folds_selected_below_median"] <= 0.8
    assert abs(res["oos_sharpe_of_selected"]) < 1.0


def test_multiple_testing_counter_matches_ledger():
    mt = validation.multiple_testing()
    assert mt["total_dev_trials"] == sum(c["trials_this_cycle"] for c in mt["cycles"])
    assert mt["cycles"][-1]["cumulative_all"] == mt["total_dev_trials"]


def test_cli_dry_run_passes_and_real_run_refuses():
    py = [sys.executable, "-m", "rq", "run-cycle"]
    assert subprocess.run(py + ["--dry-run"], cwd=ROOT, capture_output=True).returncode == 0
    assert subprocess.run(py, cwd=ROOT, capture_output=True).returncode == 2
