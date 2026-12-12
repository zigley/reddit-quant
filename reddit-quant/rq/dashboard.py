"""Static HTML scorecard built from the ledger (read-only) and the forward table. No JavaScript, no network."""
import html
import json
import sqlite3
import time

from .config import ROOT
from . import validation


def _ro(path):
    con = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    return con


def _table(head, rows):
    h = "".join(f"<th>{html.escape(str(x))}</th>" for x in head)
    b = "".join("<tr>" + "".join(f"<td>{html.escape(str(x))}</td>" for x in r) + "</tr>" for r in rows)
    return f"<table><thead><tr>{h}</tr></thead><tbody>{b}</tbody></table>"


def build(out=None):
    con = _ro(ROOT / "ledger" / "ledger.sqlite")
    fam_rows = []
    for e in con.execute("SELECT cycle, family_id, spec_hash, params_json, result_json FROM evaluations "
                         "WHERE kind='dev_evaluation' ORDER BY eval_id"):
        res = json.loads(e["result_json"])
        g = con.execute("SELECT SUM(passed) p, COUNT(*) n, GROUP_CONCAT(CASE WHEN passed=0 THEN gate END) f FROM gate_results "
                        "WHERE spec_hash=? AND stage='dev'", (e["spec_hash"],)).fetchone()
        st = con.execute("SELECT status FROM status_events WHERE spec_hash=? ORDER BY id DESC LIMIT 1", (e["spec_hash"],)).fetchone()
        sel = res["selected_trial_metrics"]
        fam_rows.append([e["cycle"], e["family_id"], e["params_json"], f"{sel['train']['sharpe']:.2f}",
                         f"{sel['validation']['sharpe']:.2f}", f"{res['dsr']['dsr']:.2f} (N={res['dsr']['n_trials']})",
                         f"{res['pbo']['pbo']:.2f}", f"{g['p']}/{g['n']}", (g["f"] or "").replace("_", " "),
                         st["status"] if st else ""])
    finals = [[r["cycle"], r["family_id"], r["accessed_at"]] for r in con.execute("SELECT * FROM final_test_access")]
    mt = validation.multiple_testing(con)
    mt_rows = [[c["cycle"], c["trials_this_cycle"], c["cumulative_all"],
                ", ".join(f"{k} {v}" for k, v in c["cumulative_by_market"].items())] for c in mt["cycles"]]
    fwd_rows = []
    fdb = ROOT / "ledger" / "forward.sqlite"
    if fdb.exists():
        f = _ro(fdb)
        last = f.execute("SELECT MAX(as_of) m FROM forward_runs").fetchone()["m"]
        for r in f.execute("SELECT * FROM forward_runs WHERE as_of=? AND run_id IN (SELECT MAX(run_id) FROM forward_runs "
                           "WHERE as_of=? GROUP BY spec_hash) ORDER BY run_id", (last, last)):
            m, b = json.loads(r["metrics_json"]), json.loads(r["benchmark_json"])
            fwd_rows.append([r["family_id"], r["forward_start"], r["last_bar"], r["n_bars"], f"{m['total_return']:.2%}",
                             m["closed_trades"], m["open_positions_at_end"], f"{b['benchmark']} {b['total_return']:.2%}"])
    css = ("body{font-family:system-ui,sans-serif;margin:24px;color:#111}table{border-collapse:collapse;margin:8px 0 24px}"
           "td,th{border:1px solid #ccc;padding:4px 8px;font-size:13px;text-align:left}th{background:#f3f3f3}"
           ".note{color:#555;font-size:13px}")
    body = [f"<h1>reddit-quant scorecard</h1><p class='note'>Built {time.strftime('%Y-%m-%d %H:%M %Z')} from the ledger "
            "(read-only). Research only. Live trading is disabled. No paper champion exists.</p>",
            "<h2>Dev evaluations (selected config per family)</h2>",
            _table(["Cycle", "Family", "Selected params", "Train Sharpe", "Val Sharpe", "DSR", "PBO", "Dev gates passed",
                    "Failed gates", "Status"], fam_rows),
            "<h2>Locked final windows opened</h2>", _table(["Cycle", "Spec family", "Opened at"], finals),
            "<h2>Cumulative multiple-testing counter</h2>",
            _table(["Cycle", "Trials this cycle", "Cumulative", "Cumulative by market"], mt_rows),
            "<h2>Forward (shadow) tracker, latest run</h2><p class='note'>Informational only. Not a gate. No orders.</p>",
            _table(["Family", "Forward start", "Last bar", "Bars", "Return", "Closed trades", "Open at end", "Benchmark"], fwd_rows)]
    out = out or ROOT / "reports" / "dashboard.html"
    out.write_text(f"<!doctype html><html><head><meta charset='utf-8'><title>reddit-quant scorecard</title>"
                   f"<style>{css}</style></head><body>{''.join(body)}</body></html>")
    return out
