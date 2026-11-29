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


def test_tick_features_see_the_jump_that_ohlc_hides() -> None:
    """ویژگی‌های تیک‌به‌تیک باید درون همان دقیقه ساخته شوند، نه از OHLC."""
    from tradeagent.lab import m1_candles_from_ticks

    ticks = []
    mid = 3600.0
    for i in range(90):
        mid += 0.05 if i % 3 else -0.04
        if i == 45:
            mid += 2.0
        ticks.append((1_760_000_000_000 + i * 500, mid - 0.1, mid + 0.1, 1 + i % 4))
    candle = m1_candles_from_ticks(ticks)[0]
    assert candle.max_jump_bp > 3.0            # جهش ۲ دلاری دیده شد
    assert candle.big_ticks >= 1
    assert candle.flips > 10                   # بازار تکه‌تکه بود
    assert candle.up_vol > 0 and candle.down_vol > 0


def test_move_target_labels_by_size_not_by_side() -> None:
    from tradeagent.ml import samples

    candles = series(400)
    xs, ys, idx = samples(candles, 2, target="move", move_bp=1.0)
    assert len(xs) == len(ys) == len(idx)
    assert set(ys) <= {0, 1}                   # بدون None: هر کندل یا بزرگ بود یا نه
    for k, i in enumerate(idx[:50]):
        move = abs(candles[i + 2].close / candles[i].close - 1.0) * 1e4
        assert ys[k] == int(move > 1.0)


def test_move_scoring_reports_base_rate_and_lift() -> None:
    from tradeagent.ml import score_move

    preds = [{"p_pos": 0.9, "y": 1, "actual_bp": 12.0},
             {"p_pos": 0.8, "y": 1, "actual_bp": -9.0},
             {"p_pos": 0.7, "y": 0, "actual_bp": 2.0},
             {"p_pos": 0.2, "y": 0, "actual_bp": 1.0},
             {"p_pos": 0.1, "y": 1, "actual_bp": -11.0}]
    out = score_move(preds, threshold=0.6, move_bp=8.0)
    assert out["base_pct"] == 60.0             # ۳ از ۵ حرکت بزرگ بود
    assert out["selected"] == 3
    assert out["precision_pct"] == 66.7
    assert out["lift_pct"] == 6.7
    assert out["auc"] > 0.6


def _bursty(n: int = 700) -> list[Candle]:
    """سری‌ای که در آن «سه دقیقهٔ پرنوسان» با فاصلهٔ منظم تکرار می‌شود؛ مدل بزرگی باید
    یاد بگیرد آن دقایق را از قبل تشخیص بدهد."""
    out: list[Candle] = []
    px = 3600.0
    t = 1_760_000_000
    for i in range(n):
        burst = (i % 12) in (0, 1, 2)
        step = (3.0 if i % 2 == 0 else -2.4) if burst else (0.05 if i % 2 == 0 else -0.05)
        prev = px
        px += step
        out.append(Candle(t=t + i * 60, open=prev, high=max(prev, px) + 0.02, low=min(prev, px) - 0.02,
                          close=px, ticks=200 if burst else 40, volume=200.0 if burst else 60.0,
                          spread_bps=1.0, up_ticks=150 if burst else 20,
                          down_ticks=50 if burst else 20,
                          max_jump_bp=3.0 if burst else 0.2,
                          big_ticks=20 if burst else 0, flips=80 if burst else 10,
                          span_sec=59.0 if burst else 20.0,
                          up_vol=150.0 if burst else 30.0, down_vol=50.0 if burst else 30.0))
    return out


def test_move_mode_trades_only_on_high_probability_candles() -> None:
    from tradeagent.ml import predict_map

    candles = _bursty(700)
    table = predict_map(candles, 2, min_train=150, target="move", move_bp=4.0, move_p_min=0.6)
    assert table, "باید دست‌کم چند کندل انتخاب شود"
    assert all(v["direction"] in ("up", "down") for v in table.values())
    assert all(v["p_move"] >= 0.6 for v in table.values())
    assert all("مدل بزرگی" in v["reason"] for v in table.values())


def test_gate_eval_compares_inside_and_outside_the_volatility_gate() -> None:
    """گیت باید «همان روش، داخل و بیرون» را نشان بدهد تا معلوم شود دانستنِ کِی ارزش دارد یا نه."""
    from tradeagent.ml import gate_eval

    candles = [Candle(t=1_760_000_000 + i * 60, open=3600.0 * (1 + 2.5e-4 * i),
                      high=3600.0 * (1 + 2.5e-4 * i), low=3600.0 * (1 + 2.5e-4 * i),
                      close=3600.0 * (1 + 2.5e-4 * i), ticks=50) for i in range(40)]
    preds = [{"i": i, "p_pos": 0.9 if i < 10 else 0.1, "actual_bp": 5.0} for i in range(0, 38)]
    out = gate_eval(candles, preds, 2, threshold=0.6, cost_bp=1.0)
    gate = out["rows"]["always_up_gate"]
    allm = out["rows"]["always_up_all"]
    assert out["selected"] == 10
    assert gate["n"] == 10 and allm["n"] == 38
    assert gate["hit_pct"] == 100.0
    assert abs(gate["per_trade_bp"] - 4.0) < 0.05   # ۵bp حرکت منهای ۱bp هزینه
    assert gate["se_bp"] == 0.0 and gate["t"] == 0.0   # همهٔ معامله‌ها دقیقاً یک اندازه‌اند
    assert out["rows"]["revert5_gate"]["per_trade_bp"] < 0


def test_breakeven_accuracy_is_arithmetic_not_modelling() -> None:
    """میانگین |حرکت| ۲.۵bp و هزینهٔ ۱bp ⇒ دقت لازم ۰.۵ + ۱/(۲×۲.۵) = ۷۰٪."""
    from tradeagent.ml import breakeven_table

    prices: list[float] = [3600.0]           # هر قدم دقیقاً ۲.۵bp (نسبت ثابت، نه مقدار ثابت)
    for _ in range(199):
        prices.append(prices[-1] * (1 + 2.5e-4))
    candles = [Candle(t=1_760_000_000 + i * 60, open=px, high=px, low=px, close=px, ticks=50)
               for i, px in enumerate(prices)]
    row = breakeven_table(candles, (1,), cost_bp=1.0)[0]
    assert abs(row["avg_abs_bp"] - 2.5) < 0.05
    assert abs(row["breakeven_pct"] - 70.0) < 0.2
    assert row["momentum_pct"] == 100.0            # روند یک‌طرفه، قاعدهٔ ۵ دقیقه همیشه درست
    assert row["gap_pct"] < 0
