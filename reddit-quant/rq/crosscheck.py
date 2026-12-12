"""Cross-check the fast engine against Backtrader on fixed samples, and time both.

Compares, per run: the trade list (symbol, entry date, exit date, bars), each trade's net PnL, the
equity curve, and the order count. Dev-segment bars only (prices truncated at the validation end),
so no locked final-test bar is read. Nothing here writes to the ledger.
"""
import json
import time

import numpy as np
import pandas as pd

from . import data as datamod
from . import engine, fastengine, metrics
from .config import ROOT, load_config, resolve_market

# (market, template, configs). Configs come from each template's own grid. No new grid values.
DEFAULT_SAMPLE = [
    ("crypto", "bollinger_meanrev", "all"),
    ("crypto", "rsi_meanrev_v2", [{"rsi_entry": 25, "trend_n": 150}, {"rsi_entry": 35, "trend_n": 50}]),
    ("crypto", "xs_momentum", [{"lookback": 126, "top_n": 3}, {"lookback": 21, "top_n": 1}]),
    ("futures", "donchian_breakout", [{"entry_n": 60, "exit_n": 30}, {"entry_n": 20, "exit_n": 10}]),
    ("futures", "sma_cross", [{"fast_n": 30, "slow_n": 200}, {"fast_n": 10, "slow_n": 100}]),
    ("us_etf", "ibs_meanrev", [{"ibs_entry": 0.2, "trend_n": 150}]),
    ("us_etf", "rsi_meanrev", [{"rsi_n": 4, "rsi_entry": 15}]),
]
STRESS = [("base", 1.0, 0), ("cost_2x", 2.0, 0), ("delay_1", 1.0, 1)]


def dev_end(cm):
    return cm["splits"]["validation"][1]


def compare(a, b):
    ta = [(t["data"], t["entry_date"], t["exit_date"], t["bars"]) for t in a["trades"]]
    tb = [(t["data"], t["entry_date"], t["exit_date"], t["bars"]) for t in b["trades"]]
    same_trades = ta == tb
    pnl_diff = float(max((abs(x["pnl"] - y["pnl"]) for x, y in zip(a["trades"], b["trades"])), default=0.0))
    ea, eb = a["equity"], b["equity"]
    same_index = ea.index.equals(eb.index)
    eq_rel = float(np.max(np.abs(ea.values / eb.values - 1))) if same_index and len(ea) else float("inf")
    return {"trades_bt": len(ta), "trades_fast": len(tb), "same_trade_list": same_trades,
            "max_trade_pnl_abs_diff": pnl_diff, "same_equity_dates": same_index, "max_equity_rel_diff": eq_rel,
            "orders_bt": len(a["orders"]), "orders_fast": len(b["orders"]),
            "rejected_bt": a["n_rejected"], "rejected_fast": b["n_rejected"]}


def run(sample=None, stress=True, tol_rel=1e-9, log=print):
    cfg = load_config()
    rows = []
    t_bt = t_fast = 0.0
    for market, template, cfgs in sample or DEFAULT_SAMPLE:
        cm = resolve_market(cfg, None if market == "us_etf" else market)
        prices = datamod.load_prices(cm, end=dev_end(cm))
        grid = engine.grid_configs(template) if cfgs == "all" else cfgs
        cache = fastengine.make_cache(prices)
        for p in grid:
            for name, cmult, dl in (STRESS if stress else STRESS[:1]):
                t0 = time.perf_counter()
                a = engine.run_backtest(cm, prices, template, p, end=dev_end(cm), cost_mult=cmult, delay_bars=dl)
                t1 = time.perf_counter()
                b = fastengine.run_backtest_fast(cm, prices, template, p, end=dev_end(cm), cost_mult=cmult,
                                                 delay_bars=dl, cache=cache)
                t2 = time.perf_counter()
                t_bt += t1 - t0
                t_fast += t2 - t1
                c = compare(a, b)
                td = cm.get("metrics", {}).get("trading_days", 252)
                va, vb = cm["splits"]["validation"]
                sa = metrics.segment_metrics(a["equity"], a["trades"], a["orders"], a["gross"], va, vb, td=td)["sharpe"]
                sb = metrics.segment_metrics(b["equity"], b["trades"], b["orders"], b["gross"], va, vb, td=td)["sharpe"]
                c.update({"market": market, "template": template, "params": p, "variant": name,
                          "val_sharpe_bt": sa, "val_sharpe_fast": sb, "bt_s": t1 - t0, "fast_s": t2 - t1})
                c["match"] = bool(c["same_trade_list"] and c["same_equity_dates"] and c["max_equity_rel_diff"] <= tol_rel)
                rows.append(c)
                if not c["match"]:
                    log(f"MISMATCH {market} {template} {p} {name}: {json.dumps({k: c[k] for k in ('trades_bt', 'trades_fast', 'max_equity_rel_diff')})}")
    summary = {"engines": {"fast": fastengine.engine_info(), "backtrader": engine.engine_info()},
               "runs": len(rows), "matched": sum(r["match"] for r in rows), "tolerance_rel_equity": tol_rel,
               "max_equity_rel_diff": max(r["max_equity_rel_diff"] for r in rows),
               "max_trade_pnl_abs_diff": max(r["max_trade_pnl_abs_diff"] for r in rows),
               "total_trades_compared": sum(r["trades_bt"] for r in rows),
               "backtrader_seconds": t_bt, "fast_seconds": t_fast, "speedup": t_bt / t_fast if t_fast else None}
    return summary, rows


def main(argv=None):
    summary, rows = run()
    out = ROOT / "reports" / "crosscheck_fastengine.json"
    out.write_text(json.dumps({"summary": summary, "rows": rows}, indent=1, default=str))
    print(json.dumps(summary, indent=1))
    return 0 if summary["matched"] == summary["runs"] else 1
