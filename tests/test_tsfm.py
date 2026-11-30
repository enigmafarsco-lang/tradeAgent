"""مدل بنیادی (tsfm): منطقِ جدول و احتمال، بدون نیاز به torch روی ماشین تست.

مدل واقعی وزن‌هایش را از HuggingFace می‌گیرد؛ اینجا خودِ forecaster تزریق می‌شود تا همان
مسیری که در اپ اجرا می‌شود آزموده شود (چندک → احتمال → تصمیم → گزارش).
"""

from __future__ import annotations

import pytest

from tradeagent.lab import Candle
from tradeagent.tsfm import BACKENDS, Forecast, prob_up, tsfm_table


def candles(n: int = 400) -> list[Candle]:
    out: list[Candle] = []
    px = 3600.0
    for i in range(n):
        px += 0.4 if i % 3 else -0.3
        out.append(Candle(t=1_760_000_000 + i * 60, open=px - 0.1, high=px + 0.2,
                          low=px - 0.2, close=px, ticks=80, volume=80.0))
    return out


def test_prob_up_maps_quantiles_to_a_probability() -> None:
    assert prob_up(3600.0, 3600.0, 3599.0, 3601.0) == 0.5          # میانه روی قیمت فعلی
    assert prob_up(3600.0, 3603.0, 3599.0, 3601.0) > 0.9           # میانه خیلی بالاتر
    assert prob_up(3600.0, 3597.0, 3599.0, 3601.0) < 0.1           # میانه خیلی پایین‌تر
    assert 0.0 <= prob_up(3600.0, 3600.5, 3599.0, 3601.0) <= 1.0


def test_table_is_built_for_every_candle_after_the_context() -> None:
    cs = candles()
    ctx = 100

    def fake(windows, horizon):                                     # noqa: ANN001, ANN202
        out = []
        for w in windows:
            last = w[-1].close
            out.append(Forecast(median=last * (1 + 3e-4), q10=last * (1 - 2e-4),
                                q90=last * (1 + 8e-4)))             # همیشه صعودی
        return out

    table = tsfm_table(cs, 3, fake, ctx=ctx, source="chronos")
    assert table
    assert min(table) == ctx - 1
    assert max(table) == len(cs) - 4
    entry = table[ctx]
    assert entry["direction"] == "up" and entry["p_up"] > 0.55
    assert "بازهٔ ۸۰٪" in entry["reason"] and "chronos" in entry["reason"]
    assert entry["horizon"] == 3


def test_min_confidence_turns_weak_forecasts_into_flat() -> None:
    cs = candles()

    def flatish(windows, horizon):                                  # noqa: ANN001, ANN202
        return [Forecast(median=w[-1].close, q10=w[-1].close * 0.999,
                         q90=w[-1].close * 1.001) for w in windows]

    table = tsfm_table(cs, 2, flatish, ctx=60, min_conf=0.2)
    assert table and all(v["direction"] == "flat" for v in table.values())


def test_backend_errors_are_persian_and_actionable() -> None:
    from tradeagent.tsfm import build_forecaster, spec

    with pytest.raises(RuntimeError, match="مدل ناشناخته"):
        build_forecaster("gpt-9")
    with pytest.raises(RuntimeError, match="مدل ناشناخته"):
        spec("gpt-9")


def test_the_zoo_lists_every_model_with_an_install_line() -> None:
    from tradeagent.tsfm import ZOO

    assert set(ZOO) >= {"chronos", "chronos-base", "chronos2", "timesfm", "moirai", "moment",
                        "kronos"}
    for kid, sp in ZOO.items():
        assert sp["install"].startswith("./scripts/install-tsfm.sh"), kid
        assert sp["model"] and sp["label"] and sp["context"] > 0
        assert sp["family"] in {"chronos", "timesfm", "moirai", "moment", "kronos"}
    assert len({sp["model"] for sp in ZOO.values()}) == len(ZOO)   # هیچ مدل تکراری نیست


def test_install_state_of_a_model_nobody_installed(tmp_path, monkeypatch) -> None:
    from tradeagent import tsfm

    ok, why = tsfm.installed("timesfm")
    assert isinstance(ok, bool) and isinstance(why, str)

    monkeypatch.setattr(tsfm, "MODEL_CACHE", tmp_path / "tsfm")
    assert tsfm.has_weights("amazon/chronos-bolt-small") is False
    d = tsfm.model_dir("amazon/chronos-bolt-small")
    d.mkdir(parents=True)
    (d / "model.safetensors").write_text("x", encoding="utf-8")
    assert tsfm.has_weights("amazon/chronos-bolt-small") is True


def test_missing_weights_raise_a_persian_hint_instead_of_hub_error(tmp_path,
                                                                    monkeypatch) -> None:
    """بدون وزن نباید سراغ hub برود (پروکسی SOCKS را نمی‌فهمد) — باید دستور دانلود بدهد."""
    from tradeagent import tsfm

    monkeypatch.setattr(tsfm, "MODEL_CACHE", tmp_path / "tsfm")
    assert tsfm.missing_weights("chronos") == ["amazon/chronos-bolt-small"]
    assert "fetch-tsfm-model.sh amazon/chronos-bolt-small" in tsfm.fetch_hint("chronos")
    with pytest.raises(RuntimeError, match="روی دیسک نیست"):
        tsfm.build_forecaster("chronos")
    # کرونوس دو مخزن لازم دارد: مدل و توکنایزر
    assert set(tsfm.missing_weights("kronos")) == {"NeoQuasar/Kronos-small",
                                                   "NeoQuasar/Kronos-Tokenizer-base"}


def test_no_gpu_means_no_silent_cpu(monkeypatch) -> None:
    """اگر کارت نباشد، بار کردن مدل باید با گزارش فارسی بایستد، نه اینکه روی CPU برود."""
    from tradeagent import tsfm

    monkeypatch.setattr(tsfm, "torch_info",
                        lambda: {"ok": True, "cuda": False, "device": "cpu", "name": "CPU",
                                 "torch": "2.x", "cuda_build": "12.4"})
    monkeypatch.setattr(tsfm, "probe_gpu", lambda: {
        "env": None, "driver_node": False, "driver_ver": "", "modules": [], "smi": None,
        "smi_err": "نصب/در PATH نیست", "wsl": False, "container": False, "dkms": None})
    with pytest.raises(RuntimeError, match="CUDA_VISIBLE_DEVICES"):
        tsfm.default_device(None)
    assert "CPU" not in tsfm.default_device("cpu")      # فقط با اجازهٔ صریح
    report = tsfm.gpu_report()
    assert "کارت CUDA در دسترس نیست" in report
    assert "درایور NVIDIA روی این سیستم لود نشده" in report


def test_band_auc_sees_big_moves_and_nothing_else() -> None:
    """AUC پهنای بازه: ۱ = مدل حرکت بزرگ را می‌فهمد، ۰.۵ = نمی‌فهمد."""
    import random

    from tradeagent.cli import _band_auc
    from tradeagent.tsfm import Candle

    def C(px: float) -> Candle:
        return Candle(t=0, open=px, high=px, low=px, close=px, ticks=1, volume=1, big_ticks=0,
                      flips=0, span_sec=60, up_vol=0, down_vol=0, vwap_dist_bp=0)

    def build(actual: list[float], spread: list[float]) -> dict:
        n = len(actual)
        cands = [C(100.0) for _ in range(n)] + [C(100.0 * (1 + m / 1e4)) for m in actual]
        return _band_auc({i: {"spread_bp": s} for i, s in enumerate(spread)}, cands, n)

    rnd = random.Random(3)
    actual = [rnd.choice([2.0, 15.0]) for _ in range(200)]
    assert build(actual, actual)["auc"] == 1.0
    assert abs(build(actual, [rnd.choice([2.0, 15.0]) for _ in range(200)])["auc"] - 0.5) < 0.1
    assert build(actual, [-a for a in actual])["auc"] == 0.0


def test_unknown_backend_defaults_are_declared() -> None:
    assert BACKENDS["chronos"]["context"] > 0
    assert "install-tsfm.sh" in BACKENDS["chronos"]["install"]
    assert "kronos" in BACKENDS["kronos"]["install"]


def test_quantile_tensor_turns_into_one_forecast_per_window() -> None:
    """شکل خروجی واقعی Chronos-Bolt: (batch, طول افق, چندک) — و ما آخرین قدم را می‌خواهیم."""
    torch = pytest.importorskip("torch")
    from tradeagent.tsfm import forecasts_from_quantiles

    q = torch.tensor([[[1.0, 2.0, 3.0], [4.0, 5.0, 6.0]],
                      [[10.0, 20.0, 30.0], [40.0, 50.0, 60.0]]])
    out = forecasts_from_quantiles(q)
    assert len(out) == 2
    assert (out[0].q10, out[0].median, out[0].q90) == (4.0, 5.0, 6.0)
    assert out[1].median == 50.0
    single = forecasts_from_quantiles(q[0:1])
    assert single[0].median == 5.0


def test_local_weights_are_preferred_over_huggingface(tmp_path, monkeypatch) -> None:
    """اگر وزن‌ها با fetch-tsfm-model.sh دانلود شده باشند، هیچ تماسی با اینترنت نباید بزند."""
    pytest.importorskip("torch")
    chronos = pytest.importorskip("chronos")
    from tradeagent import tsfm

    monkeypatch.setattr(tsfm, "MODEL_CACHE", tmp_path / "tsfm")
    local = tsfm.model_dir("amazon/chronos-bolt-small")
    local.mkdir(parents=True)
    (local / "config.json").write_text("{}", encoding="utf-8")

    seen: dict[str, object] = {}

    class FakePipe:
        @staticmethod
        def from_pretrained(name, **kw):            # noqa: ANN001, ANN003
            seen["name"] = name
            seen["kw"] = kw
            return "pipe"

    monkeypatch.setattr(chronos.BaseChronosPipeline, "from_pretrained", FakePipe.from_pretrained)
    tsfm._chronos_forecaster(tsfm.ZOO["chronos"], None, "cpu")
    assert seen["name"] == str(local)
    assert seen["kw"].get("local_files_only") is True

    # بدون پوشهٔ محلی، همان شناسهٔ huggingface باید برود
    (local / "config.json").unlink()
    tsfm._chronos_forecaster(tsfm.ZOO["chronos"], None, "cpu")
    assert seen["name"] == "amazon/chronos-bolt-small"
    assert "local_files_only" not in seen["kw"]


def test_margin_decides_how_much_conviction_counts() -> None:
    """با margin بالاتر، مدل فقط وقتی حرف می‌زند که احتمال از آن بگذرد؛ بقیه خنثی."""
    cs = candles()

    def mildly(windows, horizon):                      # noqa: ANN001, ANN202
        out = []
        for w in windows:
            last = w[-1].close
            out.append(Forecast(median=last * (1 + 1e-4), q10=last * (1 - 3e-4), q90=last * (1 + 3e-4)))
        return out

    loose = tsfm_table(cs, 2, mildly, ctx=60, margin=0.5)
    strict = tsfm_table(cs, 2, mildly, ctx=60, margin=0.75)
    assert any(v["direction"] != "flat" for v in loose.values())
    assert all(v["direction"] == "flat" for v in strict.values())
