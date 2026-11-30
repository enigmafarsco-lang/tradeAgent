"""خواندن تاریخ M1 بروکر (اکسپورت MT5) — چند قالب متداول."""

from __future__ import annotations

from pathlib import Path

import pytest

from tradeagent.history import load_bars, read_csv, summary


def _write(tmp_path: Path, name: str, text: str) -> Path:
    p = tmp_path / name
    p.write_text(text, encoding="utf-8")
    return p


def test_raw_mt5_export(tmp_path: Path) -> None:
    p = _write(tmp_path, "raw.csv",
               "2024.01.02,00:00,2062.50,2063.10,2061.90,2062.80,120,0\n"
               "2024.01.02,00:01,2062.80,2063.40,2062.60,2063.20,90,0\n")
    cs = read_csv(p)
    assert len(cs) == 2
    assert cs[0].close == pytest.approx(2062.8)
    assert cs[0].ticks == 120
    assert cs[1].t - cs[0].t == 60


def test_header_with_semicolon_and_decimal_comma(tmp_path: Path) -> None:
    p = _write(tmp_path, "hdr.csv",
               "Date;Time;Open;High;Low;Close;Volume\n"
               "2024.01.03;10:00;2064,10;2065,00;2063,90;2064,80;77\n")
    cs = read_csv(p)
    assert len(cs) == 1
    assert cs[0].open == pytest.approx(2064.1)
    assert cs[0].ticks == 77


def test_single_datetime_column(tmp_path: Path) -> None:
    p = _write(tmp_path, "dt.csv", "2024-01-04 00:00:00,2066.0,2067.0,2065.0,2066.5,55\n")
    cs = read_csv(p)
    assert len(cs) == 1 and cs[0].close == pytest.approx(2066.5)


def test_bad_rows_are_skipped(tmp_path: Path) -> None:
    p = _write(tmp_path, "bad.csv",
               "2024.01.02,00:00,2062.5,2063.1,2061.9,2062.8,10\n"
               "garbage line\n"
               "2024.01.02,00:02,,,,,0\n"
               "2024.01.02,00:03,2063.0,2063.4,2062.7,2063.1,12\n")
    cs = read_csv(p)
    assert len(cs) == 2


def test_folder_merge_sorts_and_dedupes(tmp_path: Path) -> None:
    _write(tmp_path, "a.csv", "2024.01.02,00:01,1,1,1,2,1\n2024.01.02,00:00,1,1,1,1,1\n")
    _write(tmp_path, "b.csv", "2024.01.02,00:01,1,1,1,2,1\n")   # تکراری
    cs = load_bars(tmp_path)
    assert len(cs) == 2
    assert [c.close for c in cs] == [1.0, 2.0]
    assert "2 کندل M1" in summary(cs)


def test_empty_folder_raises(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        load_bars(tmp_path)


def test_hcc_terminal_history(tmp_path: Path) -> None:
    """تاریخ خود ترمینال MT5 (`bases/<server>/history/<symbol>/*.hcc`)."""
    import datetime as dt
    import random
    import struct

    from tradeagent.history import read_hcc

    rnd = random.Random(2)
    px = 2000.0
    start = int(dt.datetime(2024, 1, 2, tzinfo=dt.timezone.utc).timestamp())
    blob = b"HC\x01\x00"
    for i in range(1200):
        o = px
        px *= 1 + rnd.gauss(0, 1e-4)
        blob += struct.pack("<qddddqiq", start + i * 60, o, max(o, px), min(o, px), px,
                            rnd.randint(1, 99), 0, 0)
    f = tmp_path / "2024.hcc"
    f.write_bytes(blob)
    cs = read_hcc(f)
    assert len(cs) == 1200
    assert cs[1].t - cs[0].t == 60
    assert 1900 < cs[-1].close < 2300


def test_hcc_garbage_is_rejected(tmp_path: Path) -> None:
    from tradeagent.history import read_hcc

    f = tmp_path / "junk.hcc"
    f.write_bytes(b"\x00" * 200_000)
    assert read_hcc(f) == []


def test_windows_to_linux_paths() -> None:
    from tradeagent.history import windows_to_linux

    assert str(windows_to_linux(r"C:\Users\joshua\AppData\Roaming\MetaQuotes\Terminal\X", "~/Wine")) \
        == str(Path.home() / "Wine/drive_c/Users/joshua/AppData/Roaming/MetaQuotes/Terminal/X")
    assert str(windows_to_linux(r"Z:\home\joshua\mt5", "~/Wine")) == "/home/joshua/mt5"
    assert windows_to_linux("", "~/Wine") is None


def test_scan_mt5_histories(tmp_path: Path) -> None:
    from tradeagent.history import scan_mt5_histories

    # روی نصب واقعی کاربر پوشه «Bases» با B بزرگ است
    sym = tmp_path / "terminal/AAA/Bases/Alpari-MT5-Demo/history/XAUUSD_i"
    sym.mkdir(parents=True)
    (sym / "2024.hcc").write_bytes(b"\x00" * 1000)
    (sym / "2025.hcc").write_bytes(b"\x00" * 1000)
    found = scan_mt5_histories([tmp_path])
    assert found and found[0]["symbol"] == "XAUUSD_i"
    assert found[0]["server"] == "Alpari-MT5-Demo"
    assert len(found[0]["files"]) == 2


def test_hcc_with_two_timeframes_keeps_m1(tmp_path: Path) -> None:
    """در فایل تاریخ MT5 چند تایم‌فریم می‌تواند باشد؛ بلندترین رشتهٔ ۱ دقیقه‌ای باید بماند."""
    import datetime as dt
    import random
    import struct

    from tradeagent.history import read_hcc

    rnd = random.Random(9)
    px = 4000.0
    t0 = int(dt.datetime(2026, 1, 5, tzinfo=dt.timezone.utc).timestamp())
    blob = b"HC\x01\x00"
    for i in range(1200):                      # M1
        o = px
        px *= 1 + rnd.gauss(0, 1e-4)
        blob += struct.pack("<qddddqiq", t0 + i * 60, o, max(o, px), min(o, px), px, 50, 0, 0)
    for i in range(400):                       # M5 در همان فایل
        o = px
        px *= 1 + rnd.gauss(0, 2e-4)
        blob += struct.pack("<qddddqiq", t0 + 1200 * 60 + i * 300, o, max(o, px), min(o, px),
                            px, 20, 0, 0)
    f = tmp_path / "mixed.hcc"
    f.write_bytes(blob)
    cs = read_hcc(f)
    assert len(cs) >= 1200
    assert all(b.t - a.t == 60 for a, b in zip(cs, cs[1:]))


def _hcc_blob(size: int, header: bytes, price_off: int, n: int = 800) -> bytes:
    import datetime as dt
    import random
    import struct

    rnd = random.Random(3)
    px = 4000.0
    t0 = int(dt.datetime(2026, 1, 5, tzinfo=dt.timezone.utc).timestamp())
    out = bytearray(header)
    for i in range(n):
        o = px
        px *= 1 + rnd.gauss(0, 1e-4)
        rec = bytearray(size)
        struct.pack_into("<q", rec, 0, t0 + i * 60)
        struct.pack_into("<4d", rec, price_off, o, max(o, px), min(o, px), px)
        struct.pack_into("<i", rec, size - 4, 90)
        out += rec
    return bytes(out)


@pytest.mark.parametrize("size,header,price_off", [
    (60, b"HC\x01\x00", 8),
    (48, b"", 8),
    (56, b"\x00" * 8, 16),
    (52, b"", 12),
])
def test_hcc_layout_autodetect(tmp_path: Path, size: int, header: bytes, price_off: int) -> None:
    """چیدمان رکورد از خود داده پیدا می‌شود، نه از حدس."""
    from tradeagent.history import read_hcc

    f = tmp_path / f"{size}.hcc"
    f.write_bytes(_hcc_blob(size, header, price_off))
    cs = read_hcc(f)
    assert len(cs) == 800
    assert all(b.t - a.t == 60 for a, b in zip(cs, cs[1:]))
    assert 3000 < cs[-1].close < 5000
