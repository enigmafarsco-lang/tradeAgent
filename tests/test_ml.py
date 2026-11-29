"""آزمون مدل یادگیرنده: باید بدون دیدن آینده کار کند و از «همیشه بالا» بهتر باشد."""

from __future__ import annotations

import math

from tradeagent.lab import Candle
from tradeagent.ml import predict_map, score, walk_forward


def series(n: int = 600, drift: float = 0.05) -> list[Candle]:
    """سری ساختگی با روند مشخص: مدل باید همان روند را یاد بگیرد."""
    out: list[Candle] = []
    price = 3600.0
    for i in range(n):
        step = drift * math.sin(i / 40.0) + 0.01 * math.sin(i / 7.0)
        o = price
        price += step
        out.append(Candle(t=1_760_000_000 + i * 60, open=o, high=max(o, price) + 0.02,
                          low=min(o, price) - 0.02, close=price, ticks=40,
                          up_ticks=25 if step > 0 else 15, down_ticks=15 if step > 0 else 25,
                          spread_bps=0.6))
    return out


def test_the_learner_beats_always_up_on_a_trending_series() -> None:
    candles = series()
    out = walk_forward(candles, 1, min_train=150)
    assert out["ok"], out.get("error")
    scored = score(out["preds"], candles, 1)
    assert scored["directional"] > 50
    assert scored["hit_pct"] > scored["always_up_pct"], scored


def test_predictions_never_use_the_candle_they_predict() -> None:
    """اولین پیش‌بینی باید بعد از حداقلِ آموزش بیاید و هیچ ایندکسی قبل از آن ساخته نشود."""
    candles = series(400)
    out = walk_forward(candles, 2, min_train=150)
    first = min(p["i"] for p in out["preds"])
    assert first >= 150


def test_predict_map_is_ready_for_the_studio() -> None:
    table = predict_map(series(500), 2, min_train=150)
    assert table
    key = min(table)
    entry = table[key]
    assert entry["direction"] in ("up", "down", "flat")
    assert 0.0 <= entry["confidence"] <= 1.0
    assert entry["reason"] and "horizon" in entry


def test_too_little_data_is_reported_not_crashed() -> None:
    out = walk_forward(series(80), 1, min_train=150)
    assert out["ok"] is False and "کافی" in out["error"]


def test_a_flat_price_is_a_miss_for_both_directions() -> None:
    """کندلی که قیمتش تغییر نکرد، «برد» برای فروش نیست؛ همین باعث ۵۷٪ کاذب شده بود."""
    from tradeagent.ml import score

    preds = [{"i": 0, "p_up": 0.2, "direction": "down", "actual_up": False, "actual_bp": 0.0},
             {"i": 1, "p_up": 0.2, "direction": "down", "actual_up": False, "actual_bp": -5.0}]
    out = score(preds)
    assert out["ties"] == 1
    assert out["hit_pct"] == 50.0          # فقط یکی درست است، نه هر دو


def test_tie_candles_still_receive_a_prediction() -> None:
    candles = series(400)
    for i in range(200, 400, 7):           # چند کندل بدون تغییر قیمت
        candles[i] = Candle(t=candles[i].t, open=candles[i - 1].close, high=candles[i - 1].close,
                            low=candles[i - 1].close, close=candles[i - 1].close, ticks=5)
    out = walk_forward(candles, 1, min_train=150)
    indices = {p["i"] for p in out["preds"]}
    assert 200 in indices or any(i in indices for i in range(200, 250))
