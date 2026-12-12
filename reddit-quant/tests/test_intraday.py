"""Intraday loader: parsing, unit detection, checksum and zip safety, point-in-time filter, gaps. No network."""
import io
import zipfile

import numpy as np
import pandas as pd
import pytest

from rq import intraday


def kline_csv(start_ms, n, step_ms, unit="ms", header=False, skip=()):
    rows = []
    mult = 1000 if unit == "us" else 1
    for k in range(n):
        if k in skip:
            continue
        ot = (start_ms + k * step_ms) * mult
        ct = (start_ms + (k + 1) * step_ms) * mult - 1
        rows.append(f"{ot},100,101,99,100.5,10,{ct},1000,5,4,400,0")
    head = ",".join(intraday.COLS) + "\n" if header else ""
    return (head + "\n".join(rows) + "\n").encode()


def test_parse_ms_and_us_units():
    ms0 = int(pd.Timestamp("2024-12-31 23:00", tz="UTC").value // 10**6)
    a = intraday._parse_csv(kline_csv(ms0, 2, 3_600_000))
    us0 = int(pd.Timestamp("2025-01-01 00:00", tz="UTC").value // 10**6)
    b = intraday._parse_csv(kline_csv(us0, 2, 3_600_000, unit="us", header=True))
    assert a.attrs["time_unit"] == "ms" and b.attrs["time_unit"] == "us"
    assert str(a.index[0]) == "2024-12-31 23:00:00+00:00" and str(b.index[0]) == "2025-01-01 00:00:00+00:00"
    assert b["available_at"].iloc[0] == pd.Timestamp("2025-01-01 01:00", tz="UTC")   # known only after close


def test_checksum_and_member_checks():
    h = "a" * 64
    assert intraday.parse_checksum(f"{h}  BTCUSDT-1h-2024-01.zip\n", "BTCUSDT-1h-2024-01.zip") == h
    with pytest.raises(ValueError):
        intraday.parse_checksum(f"{h}  OTHER.zip", "BTCUSDT-1h-2024-01.zip")
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("../evil.csv", "x")
    with zipfile.ZipFile(buf) as z, pytest.raises(ValueError):
        intraday.safe_member(z, "BTCUSDT-1h-2024-01.csv")
    with pytest.raises(ValueError):
        intraday.url_for("BTC/../USDT", "1h", "2024-01")


def test_gap_report_finds_missing_bars():
    ms0 = int(pd.Timestamp("2024-01-01", tz="UTC").value // 10**6)
    df = intraday._parse_csv(kline_csv(ms0, 20, 300_000, skip=(5, 6, 12)))
    rep = intraday.gap_report(df, "5m")
    assert rep["missing_bars"] == 3 and rep["gap_count"] == 2 and rep["duplicates"] == 0
    assert rep["largest_gaps"][0][2] == 2


def test_as_of_filter_drops_unclosed_bars(tmp_path, monkeypatch):
    ms0 = int(pd.Timestamp("2024-01-01", tz="UTC").value // 10**6)
    raw = kline_csv(ms0, 24, 3_600_000)
    monkeypatch.setattr(intraday, "CACHE", tmp_path)
    p = intraday.zip_path("BTCUSDT", "1h", "2024-01")
    p.parent.mkdir(parents=True)
    with zipfile.ZipFile(p, "w") as z:
        z.writestr("BTCUSDT-1h-2024-01.csv", raw)
    df = intraday.load("BTCUSDT", "1h", as_of="2024-01-01 05:30", verify=False)
    assert len(df) == 5 and df.index[-1] == pd.Timestamp("2024-01-01 04:00", tz="UTC")
