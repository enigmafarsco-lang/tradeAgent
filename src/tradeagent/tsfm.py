"""مدل‌های بنیادی سری‌زمانی (pretrained) — هوش مصنوعیِ از پیش آموزش‌دیده، نه رگریشن دستی.

هر مدل اینجا واقعی است: وزن‌های منتشرشده، صفر آموزش روی دادهٔ کاربر (zero-shot). سنجش همان
سنجش راه‌روندهٔ بقیهٔ موتور است، پس هر مدلی که اضافه شود در همان جدول با همان دیوار ریاضی
می‌نشیند و ادعا لازم نیست.

    ./scripts/studio.sh --bench --data ~/trade-mcp/logs --predictor tsfm --tsfm timesfm

خانواده‌ها:
* **Chronos / Chronos-Bolt / Chronos-2** (آمازون) — `pip install chronos-forecasting`
* **TimesFM 2.5** (گوگل، ۲۰۰M) — `pip install "timesfm[torch]"`
* **Moirai** (سیلزفورس، uni2ts) — `pip install uni2ts`
* **MOMENT** (CMU، momentfm) — `pip install momentfm`
* **Kronos** (مخصوص کندل، AAAI 2026) — مخزن گیت‌هاب
"""

from __future__ import annotations

import math
import os
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Sequence

from .lab import Candle

#: شناسه → مشخصات مدل. هر کدام را می‌شود جدا نصب و جدا سنجید.
ZOO: dict[str, dict[str, Any]] = {
    "chronos": {
        "family": "chronos",
        "model": "amazon/chronos-bolt-small",
        "label": "Chronos-Bolt small (۴۸M، آمازون)",
        "params": "48M",
        "context": 256,
        "pip": "chronos-forecasting",
        "install": "./scripts/install-tsfm.sh chronos",
        "batch": 16,
    },
    "chronos-base": {
        "family": "chronos",
        "model": "amazon/chronos-bolt-base",
        "label": "Chronos-Bolt base (۲۰۵M، آمازون)",
        "params": "205M",
        "context": 512,
        "pip": "chronos-forecasting",
        "install": "./scripts/install-tsfm.sh chronos-base",
        "batch": 8,
    },
    "chronos2": {
        "family": "chronos",
        "model": "amazon/chronos-2",
        "label": "Chronos-2 (۱۲۰M، آمازون)",
        "params": "120M",
        "context": 512,
        "pip": "chronos-forecasting",
        "install": "./scripts/install-tsfm.sh chronos2",
        "batch": 8,
    },
    "timesfm": {
        "family": "timesfm",
        "model": "google/timesfm-2.5-200m-pytorch",
        "label": "TimesFM 2.5 (۲۰۰M، گوگل)",
        "params": "200M",
        "context": 512,
        "pip": "timesfm[torch]",
        "install": "./scripts/install-tsfm.sh timesfm",
        "batch": 16,
    },
    "moirai": {
        "family": "moirai",
        "model": "Salesforce/moirai-1.0-R-small",
        "label": "Moirai 1.0-R small (۱۱M، سیلزفورس)",
        "params": "11M",
        "context": 256,
        "pip": "uni2ts",
        "install": "./scripts/install-tsfm.sh moirai",
        "batch": 4,
    },
    "moment": {
        "family": "moment",
        "model": "AutonLab/MOMENT-1-large",
        "label": "MOMENT-1 large (۳۸۵M، CMU)",
        "params": "385M",
        "context": 512,
        "pip": "momentfm",
        "install": "./scripts/install-tsfm.sh moment",
        "batch": 2,
        # خود کتابخانه هشدار می‌دهد: «Only reconstruction head is pre-trained»؛
        # سر پیش‌بینی آموزش ندیده، پس عدد zero-shot آن معنا ندارد.
        "skip_in_all": True,
        "note": "سر forecast آموزش ندیده (خود MOMENT هشدار می‌دهد) — با --tsfm moment "
                "دستی اجرا می‌شود ولی عددش را باور نکن",
    },
    "kronos": {
        "family": "kronos",
        "model": "NeoQuasar/Kronos-small",
        "label": "Kronos small (۲۴.۷M، مخصوص کندل)",
        "params": "24.7M",
        "context": 400,
        "pip": None,
        "install": "./scripts/install-tsfm.sh kronos",
        "batch": 4,
    },
}

#: سازگاری با کد/تست قبلی
BACKENDS = ZOO

QUANTILES = (0.1, 0.5, 0.9)

#: وزن‌ها به‌جای HuggingFace hub از این پوشه هم خوانده می‌شوند (پروکسی SOCKS با hub کار نمی‌کند)
MODEL_CACHE = Path(os.environ.get("TRADEAGENT_TSFM_CACHE",
                                  Path.home() / ".cache" / "tradeagent" / "tsfm"))


def model_dir(model_id: str) -> Path:
    """پوشهٔ وزن‌های یک مدل: ~/.cache/tradeagent/tsfm/amazon__chronos-bolt-small"""
    return MODEL_CACHE / model_id.replace("/", "__")


def spec(kind: str) -> dict[str, Any]:
    """مشخصات یک مدل از باغ‌وحش؛ کلید ناشناخته خطای فارسی می‌دهد."""
    key = (kind or "chronos").lower()
    if key not in ZOO:
        raise RuntimeError(f"مدل ناشناخته: {kind} — یکی از: {', '.join(ZOO)}")
    return ZOO[key]


WEIGHT_FILES = ("config.json", "model.ckpt", "model.safetensors", "weights.pth")


def has_weights(model_id: str) -> bool:
    """آیا وزن‌های این مدل از قبل روی دیسک هست؟ (هر خانواده اسم فایل خودش را دارد)"""
    local = model_dir(model_id)
    return any((local / name).exists() for name in WEIGHT_FILES)


def weight_repos(kind: str) -> list[str]:
    """همهٔ مخزن‌هایی که این مدل برای اجرا لازم دارد (Kronos دو تا دارد)."""
    sp = spec(kind)
    repos = [sp["model"]]
    if sp["family"] == "kronos":
        repos.append("NeoQuasar/Kronos-Tokenizer-base")
    return repos


def missing_weights(kind: str) -> list[str]:
    return [r for r in weight_repos(kind) if not has_weights(r)]


def fetch_hint(kind: str) -> str:
    repos = " ".join(missing_weights(kind) or weight_repos(kind))
    return f"./scripts/fetch-tsfm-model.sh {repos}"


def _require_weights(kind: str) -> None:
    """بدون وزن، hub پایتونی پروکسی SOCKS را نمی‌فهمد و خطای گیج‌کننده می‌دهد.
    پس همان اول با زبان آدم حرف می‌زنیم و هیچ تماسی با اینترنت نمی‌زنیم."""
    missing = missing_weights(kind)
    if missing:
        raise RuntimeError(
            f"وزن‌های {kind} روی دیسک نیست ({', '.join(missing)}) — یک‌بار دانلود کن: "
            f"{fetch_hint(kind)}"
        )


def _local_or_id(model_id: str) -> tuple[str, dict[str, Any]]:
    """اگر وزن‌ها از قبل دانلود شده‌اند، مسیر محلی + local_files_only."""
    if has_weights(model_id):
        return str(model_dir(model_id)), {"local_files_only": True}
    return model_id, {}


def torch_info() -> dict[str, Any]:
    """کارت گرافیک را از خود torch بپرس، نه از حدس. (درسِ CPU/GPU قبلی)"""
    try:
        import torch  # noqa: PLC0415
    except Exception as exc:                      # noqa: BLE001
        return {"ok": False, "cuda": False, "why": f"torch نصب نیست ({type(exc).__name__})",
                "device": "cpu"}
    try:
        cuda = bool(torch.cuda.is_available())
        name = torch.cuda.get_device_name(0) if cuda else "CPU"
        return {"ok": True, "cuda": cuda, "device": "cuda" if cuda else "cpu",
                "name": name, "torch": torch.__version__,
                "cuda_build": getattr(torch.version, "cuda", None)}
    except Exception as exc:                      # noqa: BLE001
        return {"ok": True, "cuda": False, "device": "cpu", "name": f"CPU ({exc})",
                "torch": getattr(torch, "__version__", "?")}


def _run(cmd: list[str], timeout: int = 8) -> tuple[int, str, str]:
    import subprocess                                  # noqa: PLC0415

    try:
        out = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    except FileNotFoundError:
        return 127, "", "not found"
    except Exception as exc:                           # noqa: BLE001
        return 126, "", type(exc).__name__
    return out.returncode, out.stdout or "", out.stderr or ""


def _first_line(text: str, limit: int = 90) -> str:
    for line in (text or "").strip().splitlines():
        if line.strip():
            return line.strip()[:limit]
    return ""


def probe_gpu() -> dict[str, Any]:
    """شواهد سخت دربارهٔ کارت — مستقل از torch، تا حتی وقتی torch لنگ است جواب بدهد."""
    import os                                          # noqa: PLC0415
    from pathlib import Path as _P                      # noqa: PLC0415

    ev: dict[str, Any] = {"env": os.environ.get("CUDA_VISIBLE_DEVICES")}
    ev["driver_node"] = _P("/proc/driver/nvidia/version").exists()
    ev["driver_ver"] = _first_line(
        _P("/proc/driver/nvidia/version").read_text(encoding="utf-8", errors="ignore")
        if ev["driver_node"] else "")
    ev["modules"] = [ln.split()[0] for ln in
                     (_P("/proc/modules").read_text(encoding="utf-8", errors="ignore").splitlines()
                      if _P("/proc/modules").exists() else [])
                     if ln.startswith("nvidia")]
    smi = None
    for path in ("nvidia-smi", "/usr/bin/nvidia-smi", "/usr/local/bin/nvidia-smi",
                 "/usr/lib/wsl/lib/nvidia-smi"):
        rc, out, err = _run([path, "--query-gpu=name,driver_version",
                             "--format=csv,noheader"])
        if rc == 0 and out.strip():
            smi = _first_line(out)
            break
    ev["smi"] = smi
    if smi is None:
        rc, out, err = _run(["nvidia-smi"])
        ev["smi_err"] = "نصب/در PATH نیست" if rc == 127 else _first_line(err or out)
    kernel = _first_line(_P("/proc/version").read_text(encoding="utf-8", errors="ignore")) \
        if _P("/proc/version").exists() else ""
    ev["wsl"] = "microsoft" in kernel.lower()
    ev["container"] = _P("/.dockerenv").exists() or _P("/run/.containerenv").exists()
    ev["dkms"] = None
    rc, out, _ = _run(["dkms", "status"])
    if rc == 0:
        ev["dkms"] = " | ".join(ln.strip() for ln in out.splitlines()[:3])[:110]
    return ev


def gpu_diagnosis() -> tuple[str, list[str]]:
    """حکم + قدم بعدی. یک جملهٔ روشن، نه فهرست بی‌پایان."""
    ev = probe_gpu()
    if ev["env"] == "":
        return ("CUDA_VISIBLE_DEVICES خالی است — torch عمداً هیچ کارتی نمی‌بیند.",
                ["unset CUDA_VISIBLE_DEVICES"])
    if not ev["driver_node"] and not ev["modules"]:
        if ev["smi"] is None:
            if ev["container"]:
                return ("داخل کانتینر هستی و کارت به آن پاس داده نشده.",
                        ["docker run --gpus all …  (یا اپ را بیرون کانتینر بزن)"])
            if ev["wsl"]:
                return ("روی WSL، درایور NVIDIA ویندوز دیده نمی‌شود.",
                        ["در ویندوز درایور NVIDIA را نصب/به‌روز کن، بعد: "
                         "/usr/lib/wsl/lib/nvidia-smi"])
            return ("درایور NVIDIA روی این سیستم لود نشده (نه ماژول، نه nvidia-smi).",
                    ["sudo apt install --reinstall nvidia-driver-<نسخهٔ سازگار> && sudo reboot",
                     "یا اگر نصب است: sudo modprobe nvidia"])
        return ("درایور هست ولی ماژول کرنل لود نشده.",
                ["sudo modprobe nvidia  (یا: ./scripts/fix_gpu.sh)"])
    if ev["smi"] is None:
        return ("درایور هست ولی nvidia-smi پیدا نمی‌شود (PATH/نصب ناقص).",
                ["export PATH=/usr/bin:$PATH && nvidia-smi",
                 "یا: sudo apt install --reinstall nvidia-utils-<نسخه>"])
    return ("درایور و nvidia-smi هستند؛ مشکل در torch/CUDA است.",
            ["./scripts/install-tsfm.sh repair  (torch هم‌نسخه را برمی‌گرداند)"])


def gpu_report() -> str:
    """چرا CUDA نیست — با شواهد و یک قدم بعدی."""
    info = torch_info()
    if info.get("cuda"):
        return (f"CUDA آماده · {info.get('name')} · torch {info.get('torch')} "
                f"(cuda {info.get('cuda_build')})")
    ev = probe_gpu()
    verdict, steps = gpu_diagnosis()
    lines = [
        "کارت CUDA در دسترس نیست (torch.cuda.is_available() = False).",
        f"  حکم: {verdict}",
        f"  CUDA_VISIBLE_DEVICES = {ev['env'] if ev['env'] is not None else '<تنظیم نشده>'}",
        f"  /proc/driver/nvidia/version: {'هست — ' + ev['driver_ver'] if ev['driver_node'] else 'نیست'}",
        f"  ماژول‌های nvidia: {', '.join(ev['modules']) if ev['modules'] else 'هیچ'}",
        f"  nvidia-smi: {ev['smi'] or ev.get('smi_err') or 'پیدا نشد'}",
        f"  torch {info.get('torch')} · build cuda {info.get('cuda_build')}",
        "قدم بعدی:",
    ]
    lines += [f"  {i}) {s}" for i, s in enumerate(steps, 1)]
    lines.append("  (اجرای آگاهانه روی CPU: --tsfm-device cpu)")
    return "\n".join(lines)


def try_gpu_fix() -> str:
    """بدون پرسیدن رمز گیر نمی‌کند: اگر sudo بی‌رمز باشد، ماژول را لود می‌کند."""
    ev = probe_gpu()
    tried = []
    if not ev["driver_node"]:
        rc, out, err = _run(["sudo", "-n", "modprobe", "nvidia"], timeout=25)
        tried.append(f"sudo -n modprobe nvidia → کد {rc}" + (f" · {_first_line(err, 60)}" if rc else ""))
    if not probe_gpu()["driver_node"] and ev["dkms"] is None:
        tried.append("dkms روی این سیستم نیست")
    return "\n".join(tried) or "چیزی برای ترمیم پیدا نشد"


def default_device(device: str | None = None) -> str:
    """پیش‌فرض همیشه کارت است. اگر کارت نباشد، با صدای بلند می‌ایستیم — نه CPU بی‌صدا."""
    info = torch_info()
    if device:
        if str(device).startswith("cuda") and not info.get("cuda"):
            raise RuntimeError(gpu_report())
        return str(device)
    if info.get("cuda"):
        return "cuda"
    raise RuntimeError(gpu_report())


def installed(kind: str) -> tuple[bool, str]:
    """آیا بستهٔ این مدل نصب است؟ (وزن‌ها ممکن است بعداً دانلود شوند)"""
    key = (kind or "").lower()
    try:
        sp = spec(key)
    except RuntimeError as exc:
        return False, str(exc)
    family = sp["family"]
    module = {"chronos": "chronos", "timesfm": "timesfm", "moirai": "uni2ts.model.moirai",
              "moment": "momentfm", "kronos": None}[family]
    if module is None:
        root = Path(os.environ.get("KRONOS_PATH", "~/Kronos")).expanduser()
        return (root / "model").is_dir(), f"KRONOS_PATH={root}"
    try:
        __import__(module)
    except Exception as exc:                       # noqa: BLE001
        return False, f"import نشد: {type(exc).__name__}"
    return True, f"{module} نصب است"


def free_gpu() -> None:
    """بین دو مدل، حافظهٔ کارت را آزاد می‌کند — وگرنه مدل دوم روی ۶ گیگ جا نمی‌شود."""
    import gc

    gc.collect()
    try:
        import torch                                    # noqa: PLC0415
    except Exception:                                   # noqa: BLE001
        return
    try:
        if torch.cuda.is_available():
            torch.cuda.empty_cache()
            torch.cuda.ipc_collect()
    except Exception:                                   # noqa: BLE001
        pass


def _f(z: float) -> float:
    return 1.0 / (1.0 + math.exp(-max(-30.0, min(30.0, z))))


def prob_up(last_close: float, median: float, q10: float, q90: float) -> float:
    """از چندک‌ها احتمال بالا رفتن را درمی‌آورد: میانگین = میانه، پهنای ۸۰٪ ≈ ۲.۵۶σ."""
    spread = max(1e-9, (q90 - q10) / 2.5631)
    return round(_f((median - last_close) / spread), 4)


@dataclass
class Forecast:
    median: float
    q10: float
    q90: float

    def as_dict(self) -> dict[str, float]:
        return {"median": self.median, "q10": self.q10, "q90": self.q90}


def _empirical_band(closes: Sequence[float], horizon: int, median: float) -> tuple[float, float]:
    """مدل‌هایی که فقط «نقطه» می‌دهند باند ندارند؛ باند را از نوسان واقعی اخیر بازار می‌سازیم."""
    steps = []
    for k in range(max(1, len(closes) - horizon)):
        a, b = closes[k], closes[k + horizon]
        if a:
            steps.append((b - a) / a)
    if not steps:
        return median, median
    mean = sum(steps) / len(steps)
    var = sum((s - mean) ** 2 for s in steps) / len(steps)
    sd = math.sqrt(var) * closes[-1]
    return median - 1.2816 * sd, median + 1.2816 * sd


def forecasts_from_quantiles(quantiles: Any) -> list[Forecast]:
    """(batch, طول افق, تعداد چندک) → یک Forecast برای هر پنجره، از آخرین قدم افق."""
    out: list[Forecast] = []
    for q in quantiles:
        q = q.detach().cpu() if hasattr(q, "detach") else q
        while getattr(q, "dim", lambda: 0)() == 3:
            q = q[0]
        row = q[-1]
        out.append(Forecast(median=float(row[1]), q10=float(row[0]), q90=float(row[2])))
    return out


def _chronos_forecaster(sp: dict[str, Any], model: str | None,
                        device: str | None) -> Callable[..., list[Forecast]]:
    import torch                                       # noqa: PLC0415
    from chronos import BaseChronosPipeline            # noqa: PLC0415

    name = model or sp["model"]
    dev = device or torch_info().get("device", "cpu")
    dtype = torch.bfloat16 if dev.startswith("cuda") else torch.float32
    path, extra = _local_or_id(name)
    pipe = BaseChronosPipeline.from_pretrained(path, device_map=dev, torch_dtype=dtype, **extra)

    def run(windows: Sequence[Sequence[Candle]], horizon: int) -> list[Forecast]:
        ctx = [torch.tensor([c.close for c in w], dtype=torch.float32) for w in windows]
        quantiles, _mean = pipe.predict_quantiles(
            inputs=ctx, prediction_length=horizon, quantile_levels=list(QUANTILES))
        return forecasts_from_quantiles(quantiles)

    return run


def _timesfm_forecaster(sp: dict[str, Any], model: str | None,
                        device: str | None) -> Callable[..., list[Forecast]]:
    import numpy as np                                  # noqa: PLC0415
    import timesfm                                      # noqa: PLC0415
    import torch                                        # noqa: PLC0415

    torch.set_float32_matmul_precision("high")
    name = model or sp["model"]
    path, _extra = _local_or_id(name)
    tfm = timesfm.TimesFM_2p5_200M_torch.from_pretrained(path)
    tfm.compile(timesfm.ForecastConfig(
        max_context=int(sp["context"]), max_horizon=256, normalize_inputs=True,
        use_continuous_quantile_head=True, force_flip_invariance=True,
        infer_is_positive=False, fix_quantile_crossing=True,
    ))

    def run(windows: Sequence[Sequence[Candle]], horizon: int) -> list[Forecast]:
        series = [np.asarray([c.close for c in w], dtype=np.float32) for w in windows]
        _point, q = tfm.forecast(horizon=horizon, inputs=series)
        q = np.asarray(q)                     # (batch, h, 10): میانگین، سپس ۰.۱ … ۰.۹
        out: list[Forecast] = []
        for row in q:
            last = row[-1]
            out.append(Forecast(median=float(last[5]), q10=float(last[1]), q90=float(last[9])))
        return out

    return run


def _moirai_forecaster(sp: dict[str, Any], model: str | None,
                       device: str | None) -> Callable[..., list[Forecast]]:
    import torch                                        # noqa: PLC0415
    from uni2ts.model.moirai import MoiraiForecast, MoiraiModule   # noqa: PLC0415

    name = model or sp["model"]
    dev = device or torch_info().get("device", "cpu")
    path, extra = _local_or_id(name)
    module = MoiraiModule.from_pretrained(path, **extra)
    ctx_len = int(sp["context"])
    cache: dict[int, Any] = {}

    def _wrap(horizon: int) -> Any:
        if horizon not in cache:
            # «auto» در uni2ts روی دنباله‌ای به طول ctx+افق کار می‌کند و ما آینده را
            # نداریم؛ پس patch ثابت ۳۲ (ctx باید بر آن بخش‌پذیر باشد).
            cache[horizon] = MoiraiForecast(
                module=module, prediction_length=horizon, context_length=ctx_len,
                patch_size=32, num_samples=100, target_dim=1,
                feat_dynamic_real_dim=0, past_feat_dynamic_real_dim=0,
            ).to(dev).eval()
        return cache[horizon]

    def run(windows: Sequence[Sequence[Candle]], horizon: int) -> list[Forecast]:
        model_obj = _wrap(horizon)
        batch = torch.tensor([[c.close for c in w] for w in windows],
                             dtype=torch.float32).unsqueeze(-1).to(dev)
        with torch.no_grad():
            # خروجی یک تنسور است، نه توزیع: (batch, sample, h, *tgt)
            samples = model_obj(
                past_target=batch,
                past_observed_target=torch.ones_like(batch, dtype=torch.bool),
                past_is_pad=torch.zeros(batch.shape[:2], dtype=torch.bool).to(dev),
                num_samples=100,
            )
        arr = samples.detach().cpu().numpy()
        while arr.ndim > 4:                       # (batch, sample, h, 1) → (batch, sample, h)
            arr = arr[..., 0]
        out: list[Forecast] = []
        for j, w in enumerate(windows):
            path_h = arr[j, :, -1]
            med = float(np_median(path_h))
            lo = float(np_quantile(path_h, 0.1))
            hi = float(np_quantile(path_h, 0.9))
            if lo == hi:            # پراکندگی صفر: باند تجربی
                lo, hi = _empirical_band([c.close for c in w], horizon, med)
            out.append(Forecast(median=med, q10=min(lo, med), q90=max(hi, med)))
        return out

    return run


def np_median(values: Sequence[float]) -> float:
    xs = sorted(values)
    n = len(xs)
    return xs[n // 2] if n % 2 else (xs[n // 2 - 1] + xs[n // 2]) / 2.0


def np_quantile(values: Sequence[float], q: float) -> float:
    xs = sorted(values)
    if not xs:
        return 0.0
    pos = q * (len(xs) - 1)
    lo, hi = int(math.floor(pos)), int(math.ceil(pos))
    if lo == hi:
        return xs[lo]
    return xs[lo] + (xs[hi] - xs[lo]) * (pos - lo)


def _moment_forecaster(sp: dict[str, Any], model: str | None,
                       device: str | None) -> Callable[..., list[Forecast]]:
    import torch                                        # noqa: PLC0415
    from momentfm import MOMENTPipeline                 # noqa: PLC0415

    name = model or sp["model"]
    dev = device or torch_info().get("device", "cpu")
    ctx_len = int(sp["context"])
    path, extra = _local_or_id(name)
    pipe = MOMENTPipeline.from_pretrained(
        path, model_kwargs={"task_name": "forecasting", "forecast_horizon": 24,
                            "context_length": ctx_len}, **extra)
    pipe.init()
    pipe.to(dev)
    if dev.startswith("cuda"):          # ۱.۳ گیگ وزن روی کارت ۶ گیگی جا شود
        try:
            pipe.half()
        except Exception:               # noqa: BLE001
            pass
    _dtype = next(pipe.parameters()).dtype

    def run(windows: Sequence[Sequence[Candle]], horizon: int) -> list[Forecast]:
        batch = torch.tensor([[c.close for c in w] for w in windows],
                             dtype=_dtype).unsqueeze(1).to(dev)
        with torch.no_grad():
            out_t = pipe(x_enc=batch).forecast.cpu().numpy()      # (batch, h)
        out: list[Forecast] = []
        for j, w in enumerate(windows):
            med = float(out_t[j][min(horizon, out_t.shape[1]) - 1])
            lo, hi = _empirical_band([c.close for c in w], horizon, med)
            out.append(Forecast(median=med, q10=min(lo, med), q90=max(hi, med)))
        return out

    return run


def _kronos_forecaster(sp: dict[str, Any], model: str | None,
                       device: str | None) -> Callable[..., list[Forecast]]:
    import sys                                     # noqa: PLC0415

    import pandas as pd                            # noqa: PLC0415
    import torch                                   # noqa: PLC0415

    root = Path(os.environ.get("KRONOS_PATH", "~/Kronos")).expanduser()
    if not (root / "model").is_dir():
        raise RuntimeError(f"مخزن Kronos پیدا نشد در {root} — `{sp['install']}` را اجرا کن")
    sys.path.insert(0, str(root))
    from model import Kronos, KronosPredictor, KronosTokenizer   # noqa: PLC0415

    tok_name = "NeoQuasar/Kronos-Tokenizer-base"
    model_name = model or sp["model"]
    dev = device or torch_info().get("device", "cpu")
    tok_path, tok_extra = _local_or_id(tok_name)
    tokenizer = KronosTokenizer.from_pretrained(tok_path, **tok_extra)
    path, extra = _local_or_id(model_name)
    net = Kronos.from_pretrained(path, **extra)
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
        try:
            preds = predictor.predict_batch(df_list=dfs, x_timestamp_list=xs,
                                            y_timestamp_list=ys, pred_len=horizon, T=1.0,
                                            top_p=0.9, sample_count=1, verbose=False)
        except TypeError:                        # نسخه‌های قدیمی‌تر verbose را نمی‌شناسند
            preds = predictor.predict_batch(df_list=dfs, x_timestamp_list=xs,
                                            y_timestamp_list=ys, pred_len=horizon, T=1.0,
                                            top_p=0.9, sample_count=1)
        out: list[Forecast] = []
        for j, df in enumerate(preds):
            closes = [float(x) for x in df["close"].tolist()] or [windows[j][-1].close]
            med = closes[-1]
            lo, hi = _empirical_band([c.close for c in windows[j]], horizon, med)
            out.append(Forecast(median=med, q10=min(lo, med), q90=max(hi, med)))
        return out

    return run


_LOADERS: dict[str, Callable[..., Callable[..., list[Forecast]]]] = {
    "chronos": _chronos_forecaster,
    "timesfm": _timesfm_forecaster,
    "moirai": _moirai_forecaster,
    "moment": _moment_forecaster,
    "kronos": _kronos_forecaster,
}


def build_forecaster(kind: str = "chronos", model: str | None = None,
                     device: str | None = None) -> Callable[..., list[Forecast]]:
    """مدل را بار می‌کند. خطاها فارسی و صریح‌اند تا در اپ «چرا کار نکرد» معلوم باشد."""
    sp = spec(kind)
    if sp["family"] == "kronos":
        root = Path(os.environ.get("KRONOS_PATH", "~/Kronos")).expanduser()
        if not (root / "model").is_dir():
            raise RuntimeError(f"مخزن Kronos نیست در {root} — `{sp['install']}`")
    _require_weights(kind)
    loader = _LOADERS[sp["family"]]
    return loader(sp, model, default_device(device))


def tsfm_table(
    candles: Sequence[Candle], horizon: int, forecast: Callable[..., list[Forecast]],
    *, ctx: int = 256, stride: int = 1, min_conf: float = 0.0,
    margin: float = 0.55, source: str = "tsfm", batch: int = 16,
    progress: Callable[[int, int], None] | None = None,
    allow: set[int] | None = None,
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
    if allow is not None:
        # فقط کندل‌هایی که پنجره و افقشان پیوسته است — وگرنه «۶۰ کندل بعد» یعنی چند روز بعد
        indices = [i for i in indices if i in allow]
        if not indices:
            return {}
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
                "median_bp": round(move_bp, 2),
                # پهنای بازهٔ ۸۰٪ = «مدل چقدر انتظار حرکت دارد» (برای سؤال بزرگی حرکت)
                "spread_bp": round((entry["q90"] - entry["q10"]) / last * 1e4, 2) if last else 0.0,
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
