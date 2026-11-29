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
    # تیک‌به‌تیک: پرش، تکه‌تکه‌شدن و جریان حجم که در OHLC دیده نمی‌شوند
    "jump_max_bp", "jump_vs_atr", "jump20_vs_atr", "big_tick_share", "flip_rate",
    "flow", "flow5", "vwap_dist_bp", "span_ratio", "tick_size_bp",
)


def _vector(feats: dict[str, Any]) -> list[float] | None:
    row: list[float] = []
    for key in FEATURES:
        v = feats.get(key)
        if not isinstance(v, (int, float)) or math.isnan(float(v)) or math.isinf(float(v)):
            return None
        row.append(float(v))
    return row


TARGETS = {"dir": "جهت (بالا/پایین)", "move": "بزرگی حرکت (بیشتر از آستانه)"}


def samples(candles: Sequence[Candle], horizon: int, *, target: str = "dir",
            move_bp: float = 8.0) -> tuple[list[list[float]], list[int | None], list[int]]:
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
        if target == "move":
            # «آیا حرکت از آستانه بزرگ‌تر می‌شود؟» — جهتش مهم نیست، اندازه مهم است
            bp = abs(move) / candles[i].close * 1e4
            ys.append(1 if bp > move_bp else 0)
        else:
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
    target: str = "dir", move_bp: float = 8.0,
) -> dict[str, Any]:
    """آموزش راه‌رونده: برای هر کندل فقط با دادهٔ قبل از خودش پیش‌بینی می‌شود.

    margin: فاصله از ۰.۵ که کمتر از آن «خنثی» اعلام می‌شود (دست نگه داشتن، نه حدس زدن).
    """
    xs, ys, idx = samples(candles, horizon, target=target, move_bp=move_bp)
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
        if target == "move":
            direction = "flat"                     # مدل بزرگی، جهت نمی‌دهد
        else:
            direction = "up" if p > 0.5 + margin else "down" if p < 0.5 - margin else "flat"
        move = candles[idx[k] + horizon].close - candles[idx[k]].close
        preds.append({"i": idx[k], "p_up": round(p, 4), "p_pos": round(p, 4),
                      "direction": direction, "target": target,
                      "actual_up": bool(ys[k]) if ys[k] is not None else False,
                      "y": ys[k],
                      "actual_bp": round(move / candles[idx[k]].close * 1e4, 3)})
    return {"ok": True, "preds": preds, "samples": len(xs), "trained_on": min_train,
            "target": target}


def auc(preds: Sequence[dict[str, Any]]) -> float:
    """مساحت زیر ROC برای «آیا مدل بزرگیِ حرکت را از قبل می‌بیند؟» (۰.۵ = سکه)."""
    rows = [(p["p_pos"], p["y"]) for p in preds if p.get("y") is not None]
    pos = [x for x, y in rows if y == 1]
    neg = [x for x, y in rows if y == 0]
    if not pos or not neg:
        return 0.5
    score = 0.0
    for a in pos:
        for b in neg:
            score += 1.0 if a > b else 0.5 if a == b else 0.0
    return round(score / (len(pos) * len(neg)), 3)


def score_move(preds: Sequence[dict[str, Any]], *, threshold: float = 0.6,
               move_bp: float = 8.0) -> dict[str, Any]:
    """مدل بزرگی: نرخ پایه، دقتِ انتخاب‌های با اطمینان بالا، و لیفت نسبت به پایه."""
    rows = [p for p in preds if p.get("y") is not None]
    if not rows:
        return {"ok": False}
    base = sum(int(p["y"]) for p in rows) / len(rows)
    sel = [p for p in rows if p["p_pos"] >= threshold]
    hits = sum(int(p["y"]) for p in sel)
    precision = hits / len(sel) if sel else 0.0
    return {
        "ok": True,
        "n": len(rows),
        "base_pct": round(100 * base, 1),
        "selected": len(sel),
        "selected_pct": round(100 * len(sel) / len(rows), 1),
        "precision_pct": round(100 * precision, 1),
        "lift_pct": round(100 * (precision - base), 1) if sel else 0.0,
        "auc": auc(rows),
        "avg_abs_bp_all": round(sum(abs(p["actual_bp"]) for p in rows) / len(rows), 2),
        "avg_abs_bp_sel": round(sum(abs(p["actual_bp"]) for p in sel) / len(sel), 2) if sel else 0.0,
        "move_bp": move_bp,
        "threshold": threshold,
    }


def breakeven_table(candles: Sequence[Candle], horizons: Sequence[int] = (1, 2, 3, 5, 10, 15),
                    *, cost_bp: float = 1.0) -> list[dict[str, Any]]:
    """دیوارِ ریاضی: با این اندازهٔ حرکت و این هزینه، چند درصد باید درست باشی تا سربه‌سر شوی؟

    سود هر معامله = (۲p − ۱)·میانگین|حرکت| − هزینه، پس p ≥ ۰.۵ + هزینه/(۲·میانگین|حرکت|).
    این عدد هیچ ربطی به مدل ندارد؛ خاصیت بازار و هزینهٔ توست. اگر بهترین روش شناخته‌شده به آن
    نرسد، مدل بهتر هم نجاتش نمی‌دهد.
    """
    rows: list[dict[str, Any]] = []
    for h in horizons:
        moves = [(candles[i + h].close / candles[i].close - 1.0) * 1e4
                 for i in range(len(candles) - h)]
        moves = [m for m in moves if m == m]
        if not moves:
            continue
        avg_abs = sum(abs(m) for m in moves) / len(moves)
        need = 0.5 + cost_bp / (2 * avg_abs) if avg_abs else 1.0
        mo = 0
        mo_n = 0
        for i in range(5, len(candles) - h):
            ref = candles[i - 5].close
            side = 1 if candles[i].close >= ref else -1
            move = (candles[i + h].close / candles[i].close - 1.0) * 1e4
            mo_n += 1
            mo += int(side * move > 0)
        rows.append({
            "horizon": h,
            "avg_abs_bp": round(avg_abs, 2),
            "breakeven_pct": round(100 * need, 1),
            "momentum_pct": round(100 * mo / mo_n, 1) if mo_n else 0.0,
            "gap_pct": round(100 * (need - (mo / mo_n if mo_n else 0.5)), 1),
            "reachable": need <= 0.6,
        })
    return rows


STRATEGIES = {
    "always_up": "همیشه بالا (بوی دریفت)",
    "momentum5": "قاعدهٔ ۵ دقیقه (ادامهٔ روند)",
    "revert5": "برگشت از ۵ دقیقه (ضد روند)",
}


def _side(candles: Sequence[Candle], i: int, name: str) -> int:
    if name == "always_up":
        return 1
    ref = candles[max(0, i - 5)].close
    up = candles[i].close >= ref
    if name == "momentum5":
        return 1 if up else -1
    return -1 if up else 1


def gate_eval(candles: Sequence[Candle], move_preds: Sequence[dict[str, Any]], horizon: int,
              *, threshold: float = 0.6, cost_bp: float = 1.0) -> dict[str, Any]:
    """«اگر بدانیم کِی بازار تکان می‌خورد، آیا می‌شود پول درآورد؟»

    مدل بزرگی جهت نمی‌دهد؛ پس هر جهت‌دهنده (دریفت، تکانهٔ ۵ دقیقه، برگشت از آن) را یک‌بار داخل
    دقیقه‌های انتخاب‌شده و یک‌بار روی همهٔ دقیقه‌ها می‌سنجیم. اگر بهترین جهت‌دهنده داخل گیت از
    بیرونش بهتر نبود، دانستن «کِی» ارزش معاملاتی ندارد.
    """
    sel = {p["i"] for p in move_preds if p.get("p_pos", 0) >= threshold}
    out: dict[str, Any] = {"selected": len(sel), "threshold": threshold, "rows": {}}
    for name in STRATEGIES:
        for zone, indices in (("gate", [p["i"] for p in move_preds if p["i"] in sel]),
                              ("all", [p["i"] for p in move_preds])):
            trades: list[float] = []
            hits = 0
            for i in indices:
                if i + horizon >= len(candles):
                    continue
                move = (candles[i + horizon].close / candles[i].close - 1.0) * 1e4
                side = _side(candles, i, name)
                hits += int(side * move > 0)
                trades.append(side * move - cost_bp)
            n = len(trades)
            mean = sum(trades) / n if n else 0.0
            se = 0.0
            if n > 1:
                var = sum((t - mean) ** 2 for t in trades) / (n - 1)
                se = math.sqrt(var / n)
            out["rows"][f"{name}_{zone}"] = {
                "strategy": name, "zone": zone, "n": n,
                "hit_pct": round(100 * hits / n, 1) if n else 0.0,
                "net_bp": round(sum(trades), 1),
                "per_trade_bp": round(mean, 2),
                "se_bp": round(se, 2),
                # پراکندگی زیر ۰.۰۱bp در هر معامله فقط نویز ممیز شناور است، نه ریسک؛
                # در آن حالت t معنا ندارد (۳۳۴۵٫۱۱ برای نمونهٔ بی‌واریانس بی‌معناست)
                "t": round(mean / se, 2) if se >= 1e-2 else 0.0,
            }
    return out


def predict_map(candles: Sequence[Candle], horizon: int, *, margin: float = 0.02,
                min_train: int | None = None, target: str = "dir", move_bp: float = 8.0,
                move_p_min: float = 0.6) -> dict[int, dict[str, Any]]:
    """همان پیش‌بینی‌های راه‌رونده، به شکلی که استودیو مثل یک قاعده مصرفش می‌کند.

    خروجی: ایندکس کندل → {direction, confidence, strength, reason, horizon} با منبع ml.
    """
    if min_train is None:
        # هرچه داده بیشتر، آموزش اولیه بزرگ‌تر؛ ولی هرگز بیشتر از یک‌چهارم داده
        min_train = max(120, min(300, len(candles) // 4))
    if target == "move":
        return _predict_map_move(candles, horizon, min_train=min_train, move_bp=move_bp,
                                 move_p_min=move_p_min)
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


def _predict_map_move(candles: Sequence[Candle], horizon: int, *, min_train: int,
                      move_bp: float, move_p_min: float) -> dict[int, dict[str, Any]]:
    """دو مدل با هم: یکی می‌گوید «حرکت بزرگ می‌آید؟»، دیگری می‌گوید «به کدام سمت؟».

    تصمیم فقط روی کندل‌هایی ساخته می‌شود که مدل بزرگی احتمال ≥ move_p_min داده باشد؛ بقیه
    «خنثی» می‌مانند تا هزینهٔ معامله در دقیقه‌های مرده پرداخت نشود.
    """
    move_out = walk_forward(candles, horizon, min_train=min_train, target="move", move_bp=move_bp)
    dir_out = walk_forward(candles, horizon, min_train=min_train, margin=0.0)
    if not move_out.get("ok") or not dir_out.get("ok"):
        return {}
    dir_by_i = {p["i"]: p for p in dir_out["preds"]}
    table: dict[int, dict[str, Any]] = {}
    for p in move_out["preds"]:
        i = p["i"]
        if p["p_pos"] < move_p_min:
            continue
        d = dir_by_i.get(i)
        if d is None:
            continue
        side = "up" if d["p_up"] >= 0.5 else "down"
        conf = round(min(0.99, 0.4 + (p["p_pos"] - move_p_min) / max(1e-6, 1 - move_p_min) * 0.3
                         + abs(d["p_up"] - 0.5) * 0.6), 2)
        table[i] = {
            "p_up": d["p_up"],
            "p_move": p["p_pos"],
            "direction": side,
            "confidence": conf,
            "strength": conf,
            "reason": (f"مدل بزرگی: احتمال حرکت >{move_bp:g}bp برابر {p['p_pos']:.2f} · "
                       f"مدل جهت: {'صعودی' if side == 'up' else 'نزولی'} ({d['p_up']:.2f})"),
            "horizon": horizon,
            "actual_bp": p["actual_bp"],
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
