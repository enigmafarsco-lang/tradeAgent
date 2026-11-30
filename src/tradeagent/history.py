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


LAST_HCC: dict = {}          # آخرین فایل تاریخ: چیدمان و اینکه چند رکوردش بار شد


# چیدمان‌های ممکن فایل تاریخ MT5 — خودِ فایل انتخاب می‌کند
_HCC_SIZES = (60, 56, 52, 48, 44, 40, 64)
_HCC_PRICE_SLOTS = (8, 12, 16, 24)          # جای double چهار قیمت نسبت به شروع رکورد


_STEPS = (60, 120, 300, 900, 1800, 3600, 14400, 86400)


def _keep_step(rows: list[tuple], step: int) -> list[tuple]:
    """قطعه‌هایی که گامشان «step» است (پرش تعطیلات مجاز)؛ فایل می‌تواند چند
    تایم‌فریم داشته باشد، پس قطعه‌های باریک دور انداخته می‌شوند."""
    if len(rows) < 2:
        return rows
    keep: list[tuple] = []
    cur: list[tuple] = [rows[0]]
    for prev, row in zip(rows, rows[1:]):
        gap = row[0] - prev[0]
        if gap == step or gap > step * 10:
            cur.append(row)
        else:
            if len(cur) >= 200:
                keep.extend(cur)
            cur = [row]
    if len(cur) >= 200:
        keep.extend(cur)
    return keep


def _epo(c: float) -> float:
    return 1.55e9 <= c <= 1.95e9


def _layouts(raw: bytes, limit: int = 6) -> list[tuple[int, int, int, int, float]]:
    """چیدمان و گام زمانی را از خود داده پیدا کن.
    برمی‌گرداند [(size, off, step, hits, ratio)] — بهترین اول."""
    import struct

    found: list[tuple[int, int, int, int, float]] = []
    for size in _HCC_SIZES:
        if len(raw) // size < 500:
            continue
        for off in range(0, size):          # سربرگ می‌تواند هر جایی تا یک رکورد باشد
            prev = None
            hist: dict[int, int] = {}
            total = 0
            pos = off
            budget = 8000                     # نمونهٔ کافی برای تشخیص، بدون خواندن کل فایل
            while pos + 8 <= len(raw) and budget > 0:
                budget -= 1
                (t,) = struct.unpack_from("<q", raw, pos)
                pos += size
                if not _epo(t):
                    continue
                total += 1
                if prev is not None:
                    d = t - prev
                    if 0 < d <= 86400:
                        hist[d] = hist.get(d, 0) + 1
                prev = t
            if total < 400 or not hist:
                continue
            step, hits = max(hist.items(), key=lambda kv: kv[1])
            if hits < 300 or step not in _STEPS:
                continue
            found.append((size, off, step, hits, hits / max(1, total)))
    found.sort(key=lambda x: -x[3])
    return found[:limit]


def _records(raw: bytes, size: int, off: int) -> list[tuple]:
    """رکوردها را با جای قیمت درست بخوان (اول double، اگر جواب نداد float32)."""
    import struct

    for price_slot in _HCC_PRICE_SLOTS:
        if price_slot + 32 > size:
            continue
        rows: list[tuple] = []
        for pos in range(off, len(raw) - size + 1, size):
            (t,) = struct.unpack_from("<q", raw, pos)
            if not _epo(t):
                continue
            o, h_, l_, c = struct.unpack_from("<4d", raw, pos + price_slot)
            if not (0.01 < min(o, h_, l_, c) < 1e6):
                continue
            if h_ < max(o, c) - 1e-9 or l_ > min(o, c) + 1e-9:
                continue
            rows.append((int(t), o, h_, l_, c, 0))
        if len(rows) >= 500:
            return rows
    # تلاش با float32
    for price_slot in _HCC_PRICE_SLOTS:
        if price_slot + 16 > size:
            continue
        rows = []
        for pos in range(off, len(raw) - size + 1, size):
            (t,) = struct.unpack_from("<q", raw, pos)
            if not _epo(t):
                continue
            o, h_, l_, c = struct.unpack_from("<4f", raw, pos + price_slot)
            if not (0.01 < min(o, h_, l_, c) < 1e6):
                continue
            rows.append((int(t), float(o), float(h_), float(l_), float(c), 0))
        if len(rows) >= 500:
            return rows
    return []


def read_hcc(path: Path) -> list[Candle]:
    """فایل تاریخ خود MT5 (`.hcc` در `Bases/<server>/history/<symbol>/`).
    قالب مستند نیست: اندازهٔ رکورد، آفست زمان و گام زمانی از خود داده پیدا می‌شود."""
    raw = path.read_bytes()
    if len(raw) < 500 * 40:
        return []
    for size, off, step, hits, ratio in _layouts(raw):
        parsed = _records(raw, size, off)
        rows = _keep_step(parsed, step)
        LAST_HCC.update(file=path.name, bytes=len(raw), record=size, time_off=off,
                        step_s=step, hits=hits, ratio=round(ratio, 3),
                        parsed=len(parsed), kept=len(rows),
                        possible=len(raw) // size,
                        candidates=[{"record": c[0], "time_off": c[1], "step_s": c[2],
                                     "hits": c[3]} for c in _layouts(raw, limit=3)])
        if len(rows) < 500:
            continue
        return [Candle(t=t, open=o, high=h_, low=l_, close=c, ticks=0, volume=0.0,
                       big_ticks=0, flips=0, span_sec=step, up_vol=0.0, down_vol=0.0,
                       vwap_dist_bp=0.0)
                for t, o, h_, l_, c, _v in rows]
    return []


def inspect_hcc(path: Path) -> dict:
    """برای وقتی که خواندن نشد: چه دید و چرا رد کرد."""
    raw = path.read_bytes()
    out: dict = {"bytes": len(raw), "head": raw[:96].hex(" "), "layout": None, "bars": 0,
                 "candidates": []}
    cands = _layouts(raw)
    for size, off, step, hits, ratio in cands:
        out["candidates"].append({"record": size, "time_off": off, "step_s": step,
                                  "hits": hits, "ratio": round(ratio, 3)})
    for size, off, step, hits, ratio in cands:
        rows = _keep_step(_records(raw, size, off), step)
        if len(rows) >= 500:
            out.update(layout={"record": size, "time_off": off, "step_s": step,
                               "ratio": round(ratio, 3)},
                       raw_records=len(_records(raw, size, off)), bars=len(rows),
                       first=rows[0][0], last=rows[-1][0], close=round(rows[-1][4], 2))
            break
    return out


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
