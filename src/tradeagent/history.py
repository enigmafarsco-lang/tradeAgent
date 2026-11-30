"""بارهای M1 از فایل CSV بروکر (اکسپورت MT5) → کندل‌های استودیو.

دو روز لاگ تیک کافی نیست؛ الپاری دو سال تاریخ M1 دارد. این ماژول هر اکسپورتی از
MT5 را می‌خواند: `2024.01.02,00:00,2062.5,2063.1,2061.9,2062.8,120,0`، نسخهٔ
سرستون‌دار `Date,Time,Open,High,Low,Close`، `2024-01-02 00:00:00,O,H,L,C`،
با ویرگول یا نقطه‌ویرگول، تاریخ شمسی نه (فقط میلادی).
"""

from __future__ import annotations

import datetime as _dt
import re
from pathlib import Path
from typing import Iterable, Sequence

from .tsfm import Candle

_HEADER_WORDS = {
    "date", "time", "datetime", "timestamp", "open", "high", "low", "close", "volume",
    "tickvolume", "tick_vol", "tickvol", "real volume", "spread", "<date>", "<time>",
    "<open>", "<high>", "<low>", "<close>", "<tickvol>", "<vol>", "<volume>", "bar",
    "symbol", "ساعت", "تاریخ",
}
_TIME_RE = re.compile(r"^\s*(\d{1,2}):(\d{2})(?::(\d{2}))?\s*$")
_DATE_FORMATS = ("%Y.%m.%d", "%Y-%m-%d", "%Y/%m/%d", "%d.%m.%Y", "%d/%m/%Y",
                 "%m/%d/%Y", "%Y%m%d")


def _parse_date(text: str) -> _dt.date | None:
    text = text.strip().strip("<>")
    for fmt in _DATE_FORMATS:
        try:
            return _dt.datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    return None


def _parse_time(text: str) -> _dt.time | None:
    m = _TIME_RE.match(text)
    if not m:
        return None
    hh, mm, ss = int(m.group(1)), int(m.group(2)), int(m.group(3) or 0)
    return _dt.time(hh % 24, mm, ss)


def _parse_datetime(text: str) -> _dt.datetime | None:
    text = text.strip().strip("<>").replace("T", " ")
    for fmt in ("%Y.%m.%d %H:%M:%S", "%Y.%m.%d %H:%M", "%Y-%m-%d %H:%M:%S",
                "%Y-%m-%d %H:%M", "%d.%m.%Y %H:%M:%S", "%d.%m.%Y %H:%M",
                "%Y/%m/%d %H:%M:%S", "%Y/%m/%d %H:%M"):
        try:
            return _dt.datetime.strptime(text, fmt)
        except ValueError:
            continue
    if "/" in text or "-" in text:
        for fmt in ("%Y.%m.%d", "%Y-%m-%d", "%Y/%m/%d"):
            try:
                return _dt.datetime.strptime(text.split(" ")[0], fmt)
            except ValueError:
                continue
    return None


def _num(text: str) -> float | None:
    text = text.strip().strip("<>").replace(" ", "")
    if not text:
        return None
    if "," in text and "." in text:          # 2,062.50
        text = text.replace(",", "")
    elif "," in text and text.count(",") == 1 and len(text.split(",")[-1]) != 3:
        text = text.replace(",", ".")
    try:
        return float(text)
    except ValueError:
        return None


def _split(line: str) -> list[str]:
    if "\t" in line:
        return line.split("\t")
    if line.count(";") >= line.count(","):
        return line.split(";")
    return line.split(",")


def read_csv(path: Path) -> list[Candle]:
    """یک فایل → کندل‌ها. سطرهای بدِ پراکنده نادیده گرفته می‌شوند."""
    candles: list[Candle] = []
    columns: dict[str, int] | None = None
    with path.open("r", encoding="utf-8-sig", errors="replace") as fh:
        for raw in fh:
            line = raw.strip().strip('"')
            if not line or line.startswith("//") or line.startswith("#"):
                continue
            parts = _split(line)
            low = [p.strip().strip('"').lower() for p in parts]
            if columns is None and any(p in _HEADER_WORDS for p in low):
                columns = {p: k for k, p in enumerate(low)}
                continue
            ts = None
            body: Sequence[str] = parts
            if len(parts) >= 2 and _parse_date(parts[0]) and _parse_time(parts[1]):
                d, t = _parse_date(parts[0]), _parse_time(parts[1])
                ts = _dt.datetime.combine(d, t)
                body = parts[2:]
            else:
                ts = _parse_datetime(parts[0])
                body = parts[1:]
            if ts is None:
                continue
            if columns:
                def col(name: str) -> int | None:
                    return columns.get(name)
                o_i, h_i, l_i, c_i, v_i = (col("open"), col("high"), col("low"),
                                          col("close"), col("tickvol") or col("tickvolume")
                                          or col("volume") or col("vol"))
                if None in (o_i, h_i, l_i, c_i):
                    continue
                base = len(parts) - len(body)          # ستون‌های تاریخ/ساعت
                vals = []
                for idx in (o_i, h_i, l_i, c_i):
                    j = idx - base
                    vals.append(_num(body[j]) if 0 <= j < len(body) else None)
                vol = None
                if v_i is not None:
                    j = v_i - base
                    vol = _num(body[j]) if 0 <= j < len(body) else None
            else:
                if len(body) < 4:
                    continue
                vals = [_num(x) for x in body[:4]]
                vol = _num(body[4]) if len(body) > 4 else None
            if any(v is None for v in vals):
                continue
            o, h, l, c = (float(v) for v in vals)  # type: ignore[arg-type]
            if min(o, h, l, c) <= 0:
                continue
            candles.append(Candle(
                t=int(ts.replace(tzinfo=_dt.timezone.utc).timestamp()),
                open=o, high=h, low=l, close=c,
                ticks=int(vol or 0), volume=float(vol or 0),
                big_ticks=0, flips=0, span_sec=60,
                up_vol=0.0, down_vol=0.0, vwap_dist_bp=0.0,
            ))
    return candles


_HCC_LAYOUTS = (
    ("<qddddqiq", 60),      # time, O,H,L,C, tick_volume, spread, real_volume
    ("<qddddq", 52),        # بدون real_volume
)


def _plausible(times: list[int], closes: list[float]) -> bool:
    if len(times) < 500:
        return False
    if any(b <= a for a, b in zip(times, times[1:])):
        return False
    if not all(50.0 < c < 1e6 for c in closes[:: max(1, len(closes) // 500)]):
        return False
    if not (946684800 <= times[0] <= 4102444800):          # ۲۰۰۰ تا ۲۱۰۰
        return False
    steps = sorted({b - a for a, b in zip(times[:2000], times[1:2001])})
    return bool(steps) and steps[0] <= 60 <= steps[-1]


def _m1_run(rows: list[tuple]) -> list[tuple]:
    """در فایل تاریخ MT5 ممکن است چند تایم‌فریم باشد؛ بلندترین رشتهٔ یک‌دقیقه‌ای
    (با پرش‌های آخر هفته) را جدا کن — همان چیزی که برای سنجش می‌خواهیم."""
    if len(rows) < 2:
        return rows
    best: list[tuple] = []
    cur: list[tuple] = [rows[0]]
    for prev, row in zip(rows, rows[1:]):
        gap = row[0] - prev[0]
        if gap == 60 or gap > 3600:            # یک دقیقه، یا پرش تعطیلات
            cur.append(row)
        else:
            if len(cur) > len(best):
                best = cur
            cur = [row]
    if len(cur) > len(best):
        best = cur
    return best


def read_hcc(path: Path) -> list[Candle]:
    """فایل تاریخ خود MT5 (`.hcc` داخل `bases/<server>/history/<symbol>/`).
    قالب مستند نیست؛ چند چیدمان و آفست را امتحان می‌کنیم و فقط آنچه
    «زمان صعودی + قیمت معقول» می‌دهد قبول می‌شود."""
    import struct

    raw = path.read_bytes()
    if len(raw) < 60 * 500:
        return []
    best: list[Candle] = []
    for fmt, size in _HCC_LAYOUTS:
        n = len(raw) // size
        if n < 500:
            continue
        for off in (0, 4, 8, 12, 16, 24, 32, 48, 64):
            if off >= len(raw):
                continue
            times: list[int] = []
            closes: list[float] = []
            rows: list[tuple[int, float, float, float, float, int]] = []
            pos = off
            while pos + size <= len(raw):
                try:
                    vals = struct.unpack_from(fmt, raw, pos)
                except struct.error:
                    break
                t = vals[0]
                o, h, l, c = vals[1], vals[2], vals[3], vals[4]
                vol = vals[5]
                if not (946684800 <= t <= 4102444800) or min(o, h, l, c) <= 0:
                    times = []
                    break
                times.append(t)
                closes.append(c)
                rows.append((t, o, h, l, c, int(vol))) 
                pos += size
            rows = _m1_run(rows)
            if rows and _plausible([r[0] for r in rows], [r[4] for r in rows]) \
                    and len(rows) > len(best):
                best = [Candle(t=t, open=o, high=h, low=l, close=c, ticks=max(0, v),
                               volume=float(max(0, v)), big_ticks=0, flips=0, span_sec=60,
                               up_vol=0.0, down_vol=0.0, vwap_dist_bp=0.0)
                        for t, o, h, l, c, v in rows]
    return best


def discover(path: str | Path) -> list[Path]:
    p = Path(path).expanduser()
    if p.is_file():
        return [p]
    if not p.is_dir():
        return []
    out: list[Path] = []
    for pat in ("*.csv", "*.CSV", "*.txt", "*.tsv", "*.hcc"):
        out.extend(sorted(p.rglob(pat)))
    return out


def load_bars(path: str | Path) -> list[Candle]:
    """همهٔ فایل‌های مسیر را می‌خواند، تکراری‌ها را حذف و بر اساس زمان مرتب می‌کند."""
    files = discover(path)
    if not files:
        raise FileNotFoundError(f"هیچ فایل باری در {path} نبود (CSV اکسپورت MT5)")
    by_time: dict[int, Candle] = {}
    for f in files:
        try:
            bars = read_hcc(f) if f.suffix.lower() == ".hcc" else read_csv(f)
        except OSError:
            continue
        for c in bars:
            by_time[c.t] = c
    candles = [by_time[t] for t in sorted(by_time)]
    if not candles:
        raise ValueError(f"فایل‌ها خوانده شد ولی باری درست نداشتند: {[f.name for f in files[:3]]}")
    return candles


def summary(candles: Sequence[Candle]) -> str:
    if not candles:
        return "خالی"
    a = _dt.datetime.fromtimestamp(candles[0].t, _dt.timezone.utc)
    b = _dt.datetime.fromtimestamp(candles[-1].t, _dt.timezone.utc)
    days = max(1.0, (candles[-1].t - candles[0].t) / 86400)
    return (f"{len(candles):,} کندل M1 · {a:%Y-%m-%d} → {b:%Y-%m-%d} "
            f"({days:.0f} روز · {len(candles) / days:.0f} کندل/روز)")


def windows_to_linux(win_path: str, prefix: str | Path) -> Path | None:
    """`C:\\Users\\...` (مسیر ویندوزی MT5) → مسیر لینوکسی داخل پیشوند Wine."""
    if not win_path:
        return None
    p = win_path.replace("\\", "/").strip()
    drive, _, rest = p.partition(":/")
    if not rest:
        return None
    drive = drive.rstrip(":")
    if drive.upper() == "Z":
        return Path("/" + rest)
    if len(drive) == 1:
        return Path(prefix).expanduser() / f"drive_{drive.lower()}" / rest
    return None


def scan_mt5_histories(roots: Sequence[str | Path], limit: int = 20) -> list[dict]:
    """پوشه‌های تاریخ MT5 را بدون پل پیدا کن: `bases/<server>/history/<symbol>/*.hcc`."""
    out: list[dict] = []
    seen: set[str] = set()
    for root in roots:
        base = Path(str(root)).expanduser()
        if not base.is_dir():
            continue
        for path in base.rglob("history"):
            if not path.is_dir() or "/bases/" not in str(path).replace("\\", "/").lower():
                continue
            for sym in path.iterdir():
                if not sym.is_dir():
                    continue
                hccs = sorted(sym.glob("*.hcc"))
                if not hccs or str(sym) in seen:
                    continue
                seen.add(str(sym))
                size = sum(f.stat().st_size for f in hccs) / 1e6
                out.append({"dir": sym, "server": path.parent.name, "symbol": sym.name,
                            "files": [f.name for f in hccs], "mb": round(size, 1)})
                if len(out) >= limit:
                    return out
    return out


def find_symbol_data(roots: Sequence[str | Path], symbol: str = "XAUUSD",
                     limit: int = 25) -> list[dict]:
    """هر چیزی که MT5 برای این نماد روی دیسک نوشته: history (`.hcc`)، ticks (`.tkc`),
    custom و… — تا معلوم شود ترمینال تاریخ را کجا و با چه پسوندی ذخیره می‌کند."""
    out: list[dict] = []
    key = symbol.lower()
    for root in roots:
        base = Path(str(root)).expanduser()
        if not base.is_dir():
            continue
        for path in base.rglob("*"):
            try:
                if not path.is_dir() or key not in path.name.lower():
                    continue
            except OSError:
                continue
            files = [f for f in path.iterdir() if f.is_file()]
            if not files:
                continue
            size = sum(f.stat().st_size for f in files) / 1e6
            newest = max(f.stat().st_mtime for f in files)
            kinds = sorted({f.suffix.lower() for f in files})
            out.append({"dir": path, "files": len(files), "mb": round(size, 1),
                        "kinds": kinds, "newest": newest})
            if len(out) >= limit:
                return sorted(out, key=lambda d: -d["mb"])
    return sorted(out, key=lambda d: -d["mb"])
