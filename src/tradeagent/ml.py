"""پیش‌بین یادگیرنده برای ۱–۲ کندل بعد، بدون هیچ کتابخانهٔ بیرونی.

کتابخانه‌های آماری روی این ماشین نصب نیستند (sklearn نبود)، پس رگرسیون لجستیک با گرادیان نزولی
و پیاده‌سازی خالص پایتون اینجاست: استانداردسازی ویژگی‌ها + L2 + آموزش راه‌رونده (walk-forward)
تا هیچ‌وقت از آیندهٔ همان کندل استفاده نشود.
"""

from __future__ import annotations

import math
from typing import Any, Sequence

from .lab import Candle, features_at

# ویژگی‌هایی که در features_at ساخته می‌شوند؛ همهٔ آن‌ها گذشته‌نگرند
FEATURES = (
    "ret1_bp", "ret3_bp", "ret5_bp", "ret15_bp", "ret60_bp",
    "body_bp", "range_bp", "range_atr", "wick_up", "wick_down", "streak",
    "atr_bp", "vol_ratio", "tick_rate", "tick_ratio", "buy_pressure",
    "spread_bp", "spread_z", "ema20_dist", "ema60_dist",
    "velocity5", "accel", "trend_strength", "sin_hour", "cos_hour",
)


def _vector(feats: dict[str, Any]) -> list[float] | None:
    row: list[float] = []
    for key in FEATURES:
        v = feats.get(key)
        if not isinstance(v, (int, float)) or math.isnan(float(v)) or math.isinf(float(v)):
            return None
        row.append(float(v))
    return row


def samples(candles: Sequence[Candle], horizon: int) -> tuple[list[list[float]], list[int | None], list[int]]:
    """(X, y, index) برای هر کندلی که افقش کامل شده است.

    y=1 یعنی بالاتر بسته شد، y=0 پایین‌تر، و y=None یعنی دقیقاً بدون تغییر (نمونهٔ آموزش نیست،
    ولی چون در فهرست است، پیش‌بینی برایش ساخته می‌شود).
    """
    xs: list[list[float]] = []
    ys: list[int] = []
    idx: list[int] = []
    for i in range(len(candles) - horizon):
        feats = features_at(candles, i)
        if not feats:
            continue
        row = _vector(feats)
        if row is None:
            continue
        move = candles[i + horizon].close - candles[i].close
        xs.append(row)
        ys.append(None if move == 0.0 else (1 if move > 0 else 0))
        idx.append(i)
    return xs, ys, idx


class Logistic:
    """لجستیک دودویی با گرادیان نزولی؛ کوچک، قابل‌آزمون، بدون وابستگی."""

    def __init__(self, l2: float = 1e-3, lr: float = 0.15, epochs: int = 120) -> None:
        self.l2 = l2
        self.lr = lr
        self.epochs = epochs
        self.w: list[float] = []
        self.b = 0.0
        self.mu: list[float] = []
        self.sd: list[float] = []

    def fit(self, xs: Sequence[Sequence[float]], ys: Sequence[int]) -> "Logistic":
        n = len(xs)
        if n == 0:
            return self
        d = len(xs[0])
        self.mu = [sum(r[j] for r in xs) / n for j in range(d)]
        self.sd = []
        for j in range(d):
            var = sum((r[j] - self.mu[j]) ** 2 for r in xs) / n
            self.sd.append(math.sqrt(var) or 1.0)
        self.w = [0.0] * d
        self.b = 0.0
        base = sum(ys) / n
        self.b = math.log((base + 1e-6) / (1 - base + 1e-6))       # شروع از نرخ پایه
        for _ in range(self.epochs):
            gw = [0.0] * d
            gb = 0.0
            for r, y in zip(xs, ys):
                z = self.b + sum(wi * ((ri - self.mu[j]) / self.sd[j]) for j, (wi, ri) in enumerate(zip(self.w, r)))
                p = 1.0 / (1.0 + math.exp(-max(-30.0, min(30.0, z))))
                err = p - y
                gb += err
                for j in range(d):
                    gw[j] += err * ((r[j] - self.mu[j]) / self.sd[j])
            self.b -= self.lr * gb / n
            for j in range(d):
                self.w[j] -= self.lr * (gw[j] / n + self.l2 * self.w[j])
        return self

    def prob(self, row: Sequence[float]) -> float:
        if not self.w:
            return 0.5
        z = self.b + sum(wi * ((ri - self.mu[j]) / self.sd[j]) for j, (wi, ri) in enumerate(zip(self.w, row)))
        return 1.0 / (1.0 + math.exp(-max(-30.0, min(30.0, z))))


def walk_forward(
    candles: Sequence[Candle], horizon: int, *, min_train: int = 300,
    refit_every: int = 250, margin: float = 0.02,
) -> dict[str, Any]:
    """آموزش راه‌رونده: برای هر کندل فقط با دادهٔ قبل از خودش پیش‌بینی می‌شود.

    margin: فاصله از ۰.۵ که کمتر از آن «خنثی» اعلام می‌شود (دست نگه داشتن، نه حدس زدن).
    """
    xs, ys, idx = samples(candles, horizon)
    if len(xs) <= min_train + 20:
        return {"ok": False, "error": f"دادهٔ کافی نیست ({len(xs)} نمونه، {min_train + 20} لازم)"}
    model: Logistic | None = None
    preds: list[dict[str, Any]] = []
    train_x: list[list[float]] = []
    train_y: list[int] = []
    for j in range(min_train):
        if ys[j] is not None:
            train_x.append(xs[j])
            train_y.append(int(ys[j]))
    for k in range(min_train, len(xs)):
        if model is None or (k - min_train) % refit_every == 0:
            train_x = [xs[j] for j in range(k) if ys[j] is not None]
            train_y = [int(ys[j]) for j in range(k) if ys[j] is not None]
            model = Logistic().fit(train_x, train_y)
        p = model.prob(xs[k])
        direction = "up" if p > 0.5 + margin else "down" if p < 0.5 - margin else "flat"
        move = candles[idx[k] + horizon].close - candles[idx[k]].close
        preds.append({"i": idx[k], "p_up": round(p, 4), "direction": direction,
                      "actual_up": bool(ys[k]) if ys[k] is not None else False,
                      "actual_bp": round(move / candles[idx[k]].close * 1e4, 3)})
    return {"ok": True, "preds": preds, "samples": len(xs), "trained_on": min_train}


def predict_map(candles: Sequence[Candle], horizon: int, *, margin: float = 0.02,
                min_train: int | None = None) -> dict[int, dict[str, Any]]:
    """همان پیش‌بینی‌های راه‌رونده، به شکلی که استودیو مثل یک قاعده مصرفش می‌کند.

    خروجی: ایندکس کندل → {direction, confidence, strength, reason, horizon} با منبع ml.
    """
    if min_train is None:
        # هرچه داده بیشتر، آموزش اولیه بزرگ‌تر؛ ولی هرگز بیشتر از یک‌چهارم داده
        min_train = max(120, min(300, len(candles) // 4))
    out = walk_forward(candles, horizon, min_train=min_train, margin=margin)
    if not out.get("ok"):
        return {}
    table: dict[int, dict[str, Any]] = {}
    for p in out["preds"]:
        i = p["i"]
        entry = candles[i].close
        exit_px = candles[i + horizon].close if i + horizon < len(candles) else None
        move = round((exit_px / entry - 1.0) * 1e4, 1) if exit_px else 0.0
        conf = round(min(0.99, abs(p["p_up"] - 0.5) * 2), 2)
        table[i] = {
            "p_up": p["p_up"],
            "direction": p["direction"],
            "confidence": conf,
            "strength": conf,
            "reason": (f"مدل لجستیک: احتمال بالا {p['p_up']:.2f} · حرکت واقعی {move:+.1f}bp"
                       if exit_px else f"مدل لجستیک: احتمال بالا {p['p_up']:.2f}"),
            "horizon": horizon,
            "actual_bp": move,
        }
    return table


def score(preds: Sequence[dict[str, Any]], candles: Sequence[Candle] | None = None,
          horizon: int = 1, cost_bp: float = 1.0) -> dict[str, Any]:
    """دقت جهت‌دار، سهم خنثی و دقت مبنا (همیشه بالا) روی همان کندل‌ها."""
    directional = [p for p in preds if p["direction"] != "flat"]
    hits = sum(1 for p in directional
               if (p["direction"] == "up" and p["actual_up"])
               or (p["direction"] == "down" and not p["actual_up"] and p.get("actual_bp", 0.0) < 0))
    ups = sum(1 for p in preds if p["actual_up"])
    net = 0.0
    if candles is not None:
        for p in directional:
            i = p["i"]
            if i + horizon >= len(candles):
                continue
            move = (candles[i + horizon].close / candles[i].close - 1.0) * 1e4
            side = 1 if p["direction"] == "up" else -1
            net += side * move - cost_bp
    ties = sum(1 for p in preds if p.get("actual_bp") == 0.0)
    return {
        "n": len(preds),
        "ties": ties,
        "ties_pct": round(100.0 * ties / len(preds), 1) if preds else 0.0,
        "directional": len(directional),
        "hit_pct": round(100.0 * hits / len(directional), 1) if directional else 0.0,
        "flat_pct": round(100.0 * (len(preds) - len(directional)) / len(preds), 1) if preds else 0.0,
        "always_up_pct": round(100.0 * ups / len(preds), 1) if preds else 0.0,
        "net_bp": round(net, 1),
    }
