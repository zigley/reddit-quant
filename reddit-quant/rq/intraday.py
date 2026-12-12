"""Point-in-time intraday bars for crypto from Binance public archives (data.binance.vision).

Free, no account, no API key. Monthly kline zips plus their published .CHECKSUM (sha256) files.

Rules this module enforces
  * Every zip is verified against Binance's published sha256 before it is cached or parsed.
  * A zip must hold exactly one member named <SYM>-<IV>-<YYYY-MM>.csv. Nothing in it is executed.
  * All timestamps are UTC. Binance spot files use milliseconds up to 2024-12 and microseconds from
    2025-01. The unit is detected per file from the value size, never assumed.
  * Bars are indexed by open time. A bar is only known after it closes, so every row carries
    available_at = close_time. load(..., as_of=t) drops bars whose close is after t. That is the
    point-in-time guard: a strategy evaluated at time t can only see bars with available_at <= t.
  * gap_report() lists missing bars, duplicates and OHLC problems instead of filling them silently.

Raw zips are cached under data/intraday/ (gitignored, rebuildable). A manifest with one row per file
(url, sha256, bytes, retrieved_at, rows, first and last open time) is written to
data/intraday/manifest.json.
"""
import hashlib
import io
import json
import re
import time
import zipfile
from pathlib import Path

import numpy as np
import pandas as pd

from .config import ROOT

BASE_URL = "https://data.binance.vision/data/spot/monthly/klines"
CACHE = ROOT / "data" / "intraday" / "binance_spot"
MANIFEST = ROOT / "data" / "intraday" / "manifest.json"
INTERVALS = {"1m": "1min", "5m": "5min", "15m": "15min", "30m": "30min", "1h": "1h", "4h": "4h", "1d": "1D"}
COLS = ["open_time", "Open", "High", "Low", "Close", "Volume", "close_time", "quote_volume", "n_trades",
        "taker_buy_base", "taker_buy_quote", "ignore"]
USER_AGENT = "reddit-quant-research/0.1 (read-only research; public Binance archive)"
_SYM_RE = re.compile(r"^[A-Z0-9]{2,20}$")


def _check_args(sym, iv):
    if not _SYM_RE.match(sym):
        raise ValueError(f"bad symbol {sym!r}")
    if iv not in INTERVALS:
        raise ValueError(f"bad interval {iv!r}")


def month_list(start_ym, end_ym):
    p = pd.Period(start_ym, "M")
    e = pd.Period(end_ym, "M")
    out = []
    while p <= e:
        out.append(str(p))
        p += 1
    return out


def zip_path(sym, iv, ym):
    return CACHE / sym / iv / f"{sym}-{iv}-{ym}.zip"


def url_for(sym, iv, ym):
    _check_args(sym, iv)
    return f"{BASE_URL}/{sym}/{iv}/{sym}-{iv}-{ym}.zip"


def sha256_bytes(b):
    return hashlib.sha256(b).hexdigest()


def parse_checksum(text, expected_name):
    parts = text.strip().split()
    if len(parts) != 2 or parts[1] != expected_name or not re.fullmatch(r"[0-9a-f]{64}", parts[0]):
        raise ValueError(f"unexpected CHECKSUM content for {expected_name}: {text[:120]!r}")
    return parts[0]


def safe_member(zf, expected_csv):
    names = zf.namelist()
    if names != [expected_csv]:
        raise ValueError(f"zip members {names} do not match expected [{expected_csv}]")
    if "/" in expected_csv or ".." in expected_csv:
        raise ValueError("unsafe member name")
    return expected_csv


def _load_manifest():
    if MANIFEST.exists():
        return json.loads(MANIFEST.read_text())
    return {"source": "data.binance.vision spot monthly klines", "files": {}}


def _save_manifest(m):
    MANIFEST.parent.mkdir(parents=True, exist_ok=True)
    MANIFEST.write_text(json.dumps(m, indent=1, sort_keys=True))


def fetch_month(sym, iv, ym, session=None, sleep=0.2, manifest=None):
    """Download and verify one monthly zip. Returns a manifest record. Skips files already verified."""
    import requests
    _check_args(sym, iv)
    path = zip_path(sym, iv, ym)
    key = f"{sym}/{iv}/{ym}"
    own_manifest = manifest is None
    m = manifest if manifest is not None else _load_manifest()
    rec = m["files"].get(key)
    if path.exists() and rec and sha256_bytes(path.read_bytes()) == rec["sha256"]:
        return rec
    s = session or requests.Session()
    s.headers.update({"User-Agent": USER_AGENT})
    url = url_for(sym, iv, ym)
    name = f"{sym}-{iv}-{ym}.zip"
    for attempt in range(4):
        try:
            rc = s.get(url + ".CHECKSUM", timeout=30)
            if rc.status_code == 404:
                return {"missing": True, "url": url}
            rc.raise_for_status()
            want = parse_checksum(rc.text, name)
            rz = s.get(url, timeout=120)
            rz.raise_for_status()
            break
        except Exception:
            if attempt == 3:
                raise
            time.sleep(2 ** attempt)
    blob = rz.content
    got = sha256_bytes(blob)
    if got != want:
        raise ValueError(f"checksum mismatch for {name}: got {got[:12]} want {want[:12]}")
    with zipfile.ZipFile(io.BytesIO(blob)) as zf:
        member = safe_member(zf, f"{sym}-{iv}-{ym}.csv")
        df = _parse_csv(zf.read(member))
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(blob)
    rec = {"url": url, "sha256": got, "bytes": len(blob), "retrieved_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
           "rows": int(len(df)), "first_open_utc": str(df.index.min()), "last_open_utc": str(df.index.max()),
           "time_unit": df.attrs.get("time_unit")}
    m["files"][key] = rec
    if own_manifest:
        _save_manifest(m)
    time.sleep(sleep)
    return rec


def fetch_range(sym, iv, start_ym, end_ym, log=print):
    import requests
    s = requests.Session()
    m = _load_manifest()
    out = []
    try:
        for ym in month_list(start_ym, end_ym):
            rec = fetch_month(sym, iv, ym, session=s, manifest=m)
            out.append((ym, rec))
            if rec.get("missing"):
                log(f"{sym} {iv} {ym}: not published (404)")
    finally:
        _save_manifest(m)
    return out


def _to_utc(values):
    v = np.asarray(values, dtype="int64")
    # ms epoch for 2017-2030 is about 1.5e12-1.9e12, us epoch is about 1.5e15-1.9e15
    if v.max() > 10 ** 14:
        return pd.to_datetime(v, unit="us", utc=True), "us"
    return pd.to_datetime(v, unit="ms", utc=True), "ms"


def _parse_csv(raw):
    text = raw.decode("utf-8")
    first = text.split("\n", 1)[0]
    header = 0 if first.startswith("open_time") else None
    df = pd.read_csv(io.StringIO(text), header=header, names=None if header == 0 else COLS)
    if header == 0:
        df.columns = COLS[: len(df.columns)]
    ot, unit = _to_utc(df["open_time"])
    ct, _ = _to_utc(df["close_time"])
    out = pd.DataFrame({"Open": df["Open"].astype(float).values, "High": df["High"].astype(float).values,
                        "Low": df["Low"].astype(float).values, "Close": df["Close"].astype(float).values,
                        "Volume": df["Volume"].astype(float).values, "n_trades": df["n_trades"].astype("int64").values,
                        "close_time": ct}, index=pd.DatetimeIndex(ot, name="open_time_utc"))
    # A bar is usable once it has closed. Binance close_time is the last ms (or us) of the bar.
    out["available_at"] = out["close_time"].dt.ceil("1s")
    out.attrs["time_unit"] = unit
    return out


def read_month(sym, iv, ym):
    path = zip_path(sym, iv, ym)
    with zipfile.ZipFile(path) as zf:
        return _parse_csv(zf.read(safe_member(zf, f"{sym}-{iv}-{ym}.csv")))


def verify_cache(sym, iv):
    m = _load_manifest()
    bad = []
    for key, rec in m["files"].items():
        if not key.startswith(f"{sym}/{iv}/") or rec.get("missing"):
            continue
        ym = key.split("/")[-1]
        p = zip_path(sym, iv, ym)
        if not p.exists() or sha256_bytes(p.read_bytes()) != rec["sha256"]:
            bad.append(key)
    return bad


def load(sym, iv, start=None, end=None, as_of=None, verify=True):
    """Cached bars for [start, end] by open time (UTC), filtered to bars closed by as_of when given."""
    _check_args(sym, iv)
    if verify:
        bad = verify_cache(sym, iv)
        if bad:
            raise SystemExit(f"cached zips changed since manifest: {bad[:5]}")
    files = sorted((CACHE / sym / iv).glob(f"{sym}-{iv}-*.zip"))
    if not files:
        raise SystemExit(f"no cached bars for {sym} {iv}. Run: python -m rq intraday-fetch")
    parts = []
    for f in files:
        ym = f.stem.rsplit("-", 2)[-2] + "-" + f.stem.rsplit("-", 1)[-1]
        if start is not None and pd.Period(ym, "M").end_time.tz_localize("UTC") < pd.Timestamp(start, tz="UTC"):
            continue
        if end is not None and pd.Period(ym, "M").start_time.tz_localize("UTC") > pd.Timestamp(end, tz="UTC"):
            continue
        parts.append(read_month(sym, iv, ym))
    df = pd.concat(parts).sort_index()
    if start is not None:
        df = df.loc[pd.Timestamp(start, tz="UTC"):]
    if end is not None:
        df = df.loc[: pd.Timestamp(end, tz="UTC")]
    if as_of is not None:
        ts = pd.Timestamp(as_of)
        ts = ts.tz_localize("UTC") if ts.tzinfo is None else ts.tz_convert("UTC")
        df = df[df["available_at"] <= ts]
    return df


def gap_report(df, iv, max_list=20):
    """Missing bars, duplicate stamps, non-monotonic index and OHLC sanity. Nothing is filled."""
    freq = pd.Timedelta(INTERVALS[iv])
    idx = df.index
    rep = {"rows": int(len(df)), "first": str(idx.min()) if len(idx) else None,
           "last": str(idx.max()) if len(idx) else None,
           "duplicates": int(idx.duplicated().sum()), "monotonic": bool(idx.is_monotonic_increasing),
           "tz": str(idx.tz)}
    if len(idx) > 1:
        u = idx[~idx.duplicated()].sort_values()
        d = u[1:] - u[:-1]
        gaps = np.where(d > freq)[0]
        missing = int(sum(int(d[i] / freq) - 1 for i in gaps))
        rep["expected_rows"] = int((u[-1] - u[0]) / freq) + 1
        rep["missing_bars"] = missing
        rep["gap_count"] = int(len(gaps))
        rep["largest_gaps"] = sorted(([str(u[i]), str(u[i + 1]), int(d[i] / freq) - 1] for i in gaps),
                                     key=lambda g: -g[2])[:max_list]
        rep["off_grid_stamps"] = int(((u - u[0]) % freq != pd.Timedelta(0)).sum())
    bad_hl = (df["High"] < df[["Open", "Close", "Low"]].max(axis=1) - 1e-12) | \
             (df["Low"] > df[["Open", "Close", "High"]].min(axis=1) + 1e-12)
    rep["ohlc_inconsistent_rows"] = int(bad_hl.sum())
    rep["non_positive_rows"] = int((df[["Open", "High", "Low", "Close"]] <= 0).any(axis=1).sum())
    rep["zero_volume_rows"] = int((df["Volume"] == 0).sum())
    return rep
