"""Extra validation tools for reporting. They do not replace or change the pre-registered D1-D10 gates.

walk_forward_splits   rolling or anchored train/test windows in bar counts, with an embargo gap
purged_kfold          k-fold with purging of train bars whose label window overlaps the test fold, plus an
                      embargo after each test fold (Lopez de Prado, Advances in Financial ML, ch. 7)
wf_selection          re-runs the selection rule (best in-sample Sharpe) inside each walk-forward fold over an
                      existing grid of trial return series and reports how the chosen config did out of sample
multiple_testing      cumulative count of dev trials per market and overall, by cycle, from the ledger
"""
import json
import math
import sqlite3

import numpy as np
import pandas as pd

from .config import ROOT


def walk_forward_splits(n, train_bars, test_bars, step=None, anchored=False, embargo=0):
    """List of (train_idx, test_idx) integer arrays. Train always ends embargo bars before test starts."""
    if train_bars <= 0 or test_bars <= 0 or embargo < 0:
        raise ValueError("bad walk-forward sizes")
    step = step or test_bars
    out = []
    start_test = train_bars + embargo
    while start_test + test_bars <= n:
        tr_end = start_test - embargo
        tr_start = 0 if anchored else tr_end - train_bars
        out.append((np.arange(tr_start, tr_end), np.arange(start_test, start_test + test_bars)))
        start_test += step
    return out


def purged_kfold(n, n_splits=5, label_horizon=0, embargo=0):
    """K contiguous test folds. Bars whose label window [i, i+label_horizon] touches the test fold are purged
    from train, and embargo bars after the fold are dropped from train too."""
    if n_splits < 2 or n < n_splits:
        raise ValueError("need n_splits >= 2 and n >= n_splits")
    bounds = np.linspace(0, n, n_splits + 1).astype(int)
    out = []
    idx = np.arange(n)
    for k in range(n_splits):
        a, b = bounds[k], bounds[k + 1]
        test = idx[a:b]
        keep = np.ones(n, dtype=bool)
        keep[a:b] = False
        lo = max(0, a - label_horizon)          # labels of bars in [a - h, a) reach into the test fold
        keep[lo:a] = False
        keep[b:min(n, b + embargo)] = False      # embargo after the test fold
        out.append((idx[keep], test))
    return out


def _sharpe(r, td):
    r = np.asarray(r, dtype=float)
    if len(r) < 2:
        return 0.0
    s = r.std(ddof=1)
    return float(r.mean() / s * math.sqrt(td)) if s > 0 else 0.0


def wf_selection(returns, splits, td=252):
    """returns: DataFrame (bars x configs). For each fold pick the best in-sample Sharpe config and record
    its out-of-sample Sharpe and its OOS rank among all configs (1 = best)."""
    cols = list(returns.columns)
    R = returns.to_numpy(dtype=float)
    folds, oos_parts = [], []
    for tr, te in splits:
        is_sh = np.array([_sharpe(R[tr, j], td) for j in range(len(cols))])
        oos_sh = np.array([_sharpe(R[te, j], td) for j in range(len(cols))])
        best = int(np.argmax(is_sh))
        rank = int((oos_sh > oos_sh[best]).sum()) + 1
        folds.append({"test_start": str(returns.index[te[0]].date()), "test_end": str(returns.index[te[-1]].date()),
                      "chosen": cols[best], "is_sharpe": float(is_sh[best]), "oos_sharpe": float(oos_sh[best]),
                      "oos_median_all": float(np.median(oos_sh)), "oos_rank": rank, "n_configs": len(cols)})
        oos_parts.append(R[te, best])
    oos = np.concatenate(oos_parts) if oos_parts else np.array([])
    below = sum(1 for f in folds if f["oos_sharpe"] < f["oos_median_all"])
    return {"n_folds": len(folds), "oos_sharpe_of_selected": _sharpe(oos, td),
            "share_folds_selected_below_median": below / len(folds) if folds else None,
            "mean_oos_rank": float(np.mean([f["oos_rank"] for f in folds])) if folds else None,
            "distinct_configs_chosen": len({f["chosen"] for f in folds}), "folds": folds}


def multiple_testing(con=None):
    """Cumulative dev-trial counts per cycle, per market and overall, straight from the ledger trials table."""
    own = con is None
    if own:
        con = sqlite3.connect(f"file:{ROOT / 'ledger' / 'ledger.sqlite'}?mode=ro", uri=True)
    rows = con.execute("SELECT cycle, family_id, COUNT(*) FROM trials WHERE segment='dev' GROUP BY cycle, family_id "
                       "ORDER BY cycle").fetchall()
    finals = con.execute("SELECT cycle, family_id FROM final_test_access").fetchall()
    if own:
        con.close()
    per = []
    cum_market, cum_all = {}, 0
    for cycle in sorted({r[0] for r in rows}):
        this = [r for r in rows if r[0] == cycle]
        add = {}
        for _, fam, n in this:
            mk = fam.split(".")[0] if "." in fam else "us_etf"
            add[mk] = add.get(mk, 0) + n
        for mk, n in add.items():
            cum_market[mk] = cum_market.get(mk, 0) + n
        cum_all += sum(add.values())
        per.append({"cycle": cycle, "families": len(this), "trials_this_cycle": sum(add.values()),
                    "by_market_this_cycle": add, "cumulative_by_market": dict(cum_market), "cumulative_all": cum_all,
                    "final_windows_opened_this_cycle": [f for c, f in finals if c == cycle]})
    return {"cycles": per, "total_dev_trials": cum_all, "by_market": cum_market,
            "final_test_accesses": [{"cycle": c, "family_id": f} for c, f in finals],
            "expected_max_sharpe_note": "Under pure noise the best of N trials has an expected Sharpe that grows "
                                        "with sqrt(2 ln N). DSR in the gates already uses N per family. "
                                        "This counter shows the family-wide and market-wide totals."}
