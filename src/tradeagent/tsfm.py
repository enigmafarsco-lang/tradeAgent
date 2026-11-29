"""مدل‌های بنیادی سری‌زمانی (pretrained) — هوش مصنوعیِ از پیش آموزش‌دیده، نه رگریشن دستی.

دو خانوادهٔ واقعی که روی همین ماشین (RTX 4060) اجرا می‌شوند:

* **Chronos-Bolt** (amazon/chronos-bolt-small، ۴۸M) — `pip install chronos-forecasting`؛
  ورودی سری قیمت، خروجی چندک (quantile) برای N کندل بعد. عمومی است ولی روی صدها میلیون
  سری آموزش دیده و zero-shot کار می‌کند: هیچ آموزش روی دادهٔ طلا لازم نیست.
* **Kronos** (NeoQuasar/Kronos-small، ۲۴.۷M) — مدل بنیادی مخصوص کندل (AAAI 2026)؛ روی
  ۱۲ میلیارد کندل از ۴۵ بورس آموزش دیده. ورودی OHLCV، خروجی مسیر قیمت.

هیچ‌کدام «جواب سحرآمیز» نیستند: سنجش همان سنجش راه‌روندهٔ بقیهٔ موتور است. مزیتشان این است
که با دو روز دادهٔ تو هم کار می‌کنند، چون از قبل آموزش دیده‌اند.
"""

from __future__ import annotations

import math
import os
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Sequence

from .lab import Candle

#: بک‌اند → (شناسهٔ مدل پیش‌فرض، توضیح، اندازهٔ context)
BACKENDS: dict[str, dict[str, Any]] = {
    "chronos": {
        "model": "amazon/chronos-bolt-small",
        "label": "Chronos-Bolt small (۴۸M، آمازون)",
        "context": 256,
        "install": "./scripts/install-tsfm.sh",
    },
    "kronos": {
        "model": "NeoQuasar/Kronos-small",
        "label": "Kronos small (۲۴.۷M، مخصوص کندل)",
        "context": 400,
        "install": "./scripts/install-tsfm.sh kronos",
    },
}

QUANTILES = (0.1, 0.5, 0.9)

#: وزن‌ها به‌جای HuggingFace hub از این پوشه هم خوانده می‌شوند (پروکسی SOCKS با hub کار نمی‌کند)
MODEL_CACHE = Path(os.environ.get("TRADEAGENT_TSFM_CACHE",
                                  Path.home() / ".cache" / "tradeagent" / "tsfm"))


def model_dir(model_id: str) -> Path:
    """پوشهٔ وزن‌های یک مدل: ~/.cache/tradeagent/tsfm/amazon__chronos-bolt-small"""
    return MODEL_CACHE / model_id.replace("/", "__")


def torch_info() -> dict[str, Any]:
    """کارت گرافیک را از خود torch بپرس، نه از حدس. (درسِ CPU/GPU قبلی)"""
    try:
        import torch  # noqa: PLC0415
    except Exception as exc:                      # noqa: BLE001
        return {"ok": False, "why": f"torch نصب نیست ({type(exc).__name__})", "device": "cpu"}
    try:
        cuda = bool(torch.cuda.is_available())
        name = torch.cuda.get_device_name(0) if cuda else "CPU"
        return {"ok": True, "cuda": cuda, "device": "cuda" if cuda else "cpu",
                "name": name, "torch": torch.__version__}
    except Exception as exc:                      # noqa: BLE001
        return {"ok": True, "cuda": False, "device": "cpu", "name": f"CPU ({exc})",
                "torch": getattr(torch, "__version__", "?")}


def _f(z: float) -> float:
    return 1.0 / (1.0 + math.exp(-max(-30.0, min(30.0, z))))


def prob_up(last_close: float, median: float, q10: float, q90: float) -> float:
    """از چندک‌ها احتمال بالا رفتن را درمی‌آورد: میانگین = میانه، پهنای ۸۰٪ ≈ ۲.۵۶σ."""
    spread = max(1e-9, (q90 - q10) / 2.5631)
    # احتمال اینکه قیمت نهایی بالای قیمت فعلی باشد
    return round(_f((median - last_close) / spread), 4)


def forecasts_from_quantiles(quantiles: Any) -> list[Forecast]:
    """(batch, طول افق, تعداد چندک) → یک Forecast برای هر پنجره، از آخرین قدم افق.

    ترتیب چندک‌ها همان ترتیب QUANTILES است: ۰.۱ ، ۰.۵ ، ۰.۹.
    """
    out: list[Forecast] = []
    for q in quantiles:
        q = q.detach().cpu() if hasattr(q, "detach") else q
        while getattr(q, "dim", lambda: 0)() == 3:          # (1, h, q) → (h, q)
            q = q[0]
        row = q[-1]
        out.append(Forecast(median=float(row[1]), q10=float(row[0]), q90=float(row[2])))
    return out


@dataclass
class Forecast:
    median: float
    q10: float
    q90: float

    def as_dict(self) -> dict[str, float]:
        return {"median": self.median, "q10": self.q10, "q90": self.q90}


def _chronos_forecaster(model: str | None, device: str | None) -> Callable[..., list[Forecast]]:
    import torch                                       # noqa: PLC0415
    from chronos import BaseChronosPipeline            # noqa: PLC0415

    name = model or BACKENDS["chronos"]["model"]
    dev = device or torch_info().get("device", "cpu")
    dtype = torch.bfloat16 if dev.startswith("cuda") else torch.float32
    local = model_dir(name)
    if (local / "config.json").exists():
        # وزن‌ها از قبل با scripts/fetch-tsfm-model.sh دانلود شده‌اند: هیچ تماسی با اینترنت
        pipe = BaseChronosPipeline.from_pretrained(str(local), device_map=dev, torch_dtype=dtype,
                                                   local_files_only=True)
    else:
        pipe = BaseChronosPipeline.from_pretrained(name, device_map=dev, torch_dtype=dtype)

    def run(windows: Sequence[Sequence[Candle]], horizon: int) -> list[Forecast]:
        ctx = [torch.tensor([c.close for c in w], dtype=torch.float32) for w in windows]
        quantiles, _mean = pipe.predict_quantiles(
            inputs=ctx, prediction_length=horizon, quantile_levels=list(QUANTILES))
        return forecasts_from_quantiles(quantiles)

    return run


def _kronos_forecaster(model: str | None, device: str | None) -> Callable[..., list[Forecast]]:
    import sys                                     # noqa: PLC0415

    import pandas as pd                            # noqa: PLC0415
    import torch                                   # noqa: PLC0415

    root = Path(os.environ.get("KRONOS_PATH", "~/Kronos")).expanduser()
    if not (root / "model").is_dir():
        raise RuntimeError(f"مخزن Kronos پیدا نشد در {root} — KRONOS_PATH را ست کن یا "
                           f"`{BACKENDS['kronos']['install']}` را اجرا کن")
    sys.path.insert(0, str(root))
    from model import Kronos, KronosPredictor, KronosTokenizer   # noqa: PLC0415

    tok_name = "NeoQuasar/Kronos-Tokenizer-base"
    model_name = model or BACKENDS["kronos"]["model"]
    dev = device or torch_info().get("device", "cpu")
    tok_local = model_dir(tok_name)
    tokenizer = (KronosTokenizer.from_pretrained(str(tok_local))
                 if (tok_local / "config.json").exists() else KronosTokenizer.from_pretrained(tok_name))
    net = Kronos.from_pretrained(model_name)
    predictor = KronosPredictor(net, tokenizer, device=dev, max_context=512)

    def run(windows: Sequence[Sequence[Candle]], horizon: int) -> list[Forecast]:
        dfs, xs, ys = [], [], []
        for w in windows:
            df = pd.DataFrame({
                "open": [c.open for c in w], "high": [c.high for c in w],
                "low": [c.low for c in w], "close": [c.close for c in w],
                "volume": [max(1.0, float(c.ticks)) for c in w],
                "amount": [max(1.0, float(c.ticks)) * c.close for c in w],
            })
            ts = pd.to_datetime([c.t * 1000 for c in w], unit="ms")
            fut = pd.to_datetime([(w[-1].t + 60 * (k + 1)) * 1000 for k in range(horizon)],
                                 unit="ms")
            dfs.append(df)
            xs.append(pd.Series(ts))
            ys.append(pd.Series(fut))
        preds = predictor.predict_batch(df_list=dfs, x_timestamp_list=xs, y_timestamp_list=ys,
                                        pred_len=horizon, T=1.0, top_p=0.9,
                                        sample_count=1, verbose=False)
        out: list[Forecast] = []
        for df in preds:
            closes = [float(x) for x in df["close"].tolist()] or [float(windows[0][-1].close)]
            last = closes[-1]
            lo = float(df["low"].min()) if "low" in df else min(closes)
            hi = float(df["high"].max()) if "high" in df else max(closes)
            # Kronos فقط یک مسیر می‌دهد؛ باند را از دامنهٔ همان مسیر می‌گیریم (محافظه‌کارانه)
            out.append(Forecast(median=last, q10=min(lo, last), q90=max(hi, last)))
        return out

    return run


def build_forecaster(kind: str = "chronos", model: str | None = None,
                     device: str | None = None) -> Callable[..., list[Forecast]]:
    """مدل را بار می‌کند. خطاها فارسی و صریح‌اند تا در اپ «چرا کار نکرد» معلوم باشد."""
    kind = (kind or "chronos").lower()
    if kind not in BACKENDS:
        raise RuntimeError(f"بک‌اند ناشناخته: {kind} (یکی از {', '.join(BACKENDS)})")
    if kind == "chronos":
        return _chronos_forecaster(model, device)
    return _kronos_forecaster(model, device)


def tsfm_table(
    candles: Sequence[Candle], horizon: int, forecast: Callable[..., list[Forecast]],
    *, ctx: int = 256, stride: int = 1, min_conf: float = 0.0,
    margin: float = 0.55, source: str = "tsfm", batch: int = 16,
    progress: Callable[[int, int], None] | None = None,
) -> dict[int, dict[str, Any]]:
    """برای هر کندل، پنجرهٔ گذشته را به مدل می‌دهد و پیش‌بینی را به شکل جدولِ استودیو درمی‌آورد.

    چیزهایی که از چندک‌ها بیرون می‌آید، همان چیزی است که تحلیلگر می‌نویسد:
    مسیر میانه، بازهٔ ۸۰٪، و احتمال بالا رفتن. هیچ آموزش روی دادهٔ کاربر لازم نیست.
    """
    if len(candles) <= ctx + horizon:
        return {}
    # پنجره باید خودِ کندل تصمیم (i) را هم در بر بگیرد، وگرنه مدل از کندل قبل پیش‌بینی می‌کند
    # و مقایسه با close همین کندل بی‌معنا می‌شود
    indices = list(range(ctx - 1, len(candles) - horizon, max(1, stride)))
    table: dict[int, dict[str, Any]] = {}
    done = 0
    for start in range(0, len(indices), batch):
        chunk = indices[start:start + batch]
        windows = [candles[i - ctx + 1:i + 1] for i in chunk]
        try:
            preds = forecast(windows, horizon)
        except Exception as exc:                       # noqa: BLE001
            raise RuntimeError(f"مدل پیش‌بینی نداد: {exc}") from exc
        for i, fc in zip(chunk, preds):
            entry = fc.as_dict()
            last = candles[i].close
            p_up = prob_up(last, entry["median"], entry["q10"], entry["q90"])
            direction = ("up" if p_up > margin else
                         "down" if p_up < 1.0 - margin else "flat")
            conf = round(min(0.99, abs(p_up - 0.5) * 2), 2)
            move_bp = (entry["median"] / last - 1.0) * 1e4 if last else 0.0
            if conf < min_conf:
                direction = "flat"
            exit_px = candles[i + horizon].close
            table[i] = {
                "p_up": p_up,
                "direction": direction,
                "confidence": conf,
                "strength": conf,
                "reason": (f"{source}: بستهٔ پیش‌بینی‌شده {entry['median']:.2f} "
                           f"({move_bp:+.1f}bp) · بازهٔ ۸۰٪ {entry['q10']:.2f}–{entry['q90']:.2f}"),
                "horizon": horizon,
                "actual_bp": round((exit_px / last - 1.0) * 1e4, 1) if last else 0.0,
            }
        done += len(chunk)
        if progress:
            progress(done, len(indices))
    return table


def selftest(kind: str = "chronos", model: str | None = None, horizon: int = 3) -> dict[str, Any]:
    """یک پیش‌بینی واقعی روی دادهٔ مصنوعی: نصب درست است؟ روی GPU است؟ چقدر طول می‌کشد؟"""
    info = torch_info()
    px = 3600.0
    candles = []
    t = 1_760_000_000
    for i in range(300):
        px += math.sin(i / 7.0) * 0.3 + 0.02
        candles.append(Candle(t=t + i * 60, open=px - 0.1, high=px + 0.2, low=px - 0.2,
                              close=px, ticks=80, volume=80.0))
    started = time.time()
    fc = build_forecaster(kind, model)
    load_s = time.time() - started
    started = time.time()
    out = fc([candles[-128:]], horizon)
    run_s = time.time() - started
    return {"torch": info, "backend": kind, "load_sec": round(load_s, 2),
            "forecast_sec": round(run_s, 2), "horizon": horizon,
            "forecast": out[0].as_dict() if out else {}}
