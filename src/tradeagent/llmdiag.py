"""تشخیص جانِ مدل: چرا ollama جواب نمی‌دهد و چطور درستش کنیم.

یک دستور، چند پرس‌وجوی کوچک، و در آخر همان خطی که خودِ ollama در لاگش می‌نویسد.
بدون این، تنها چیزی که می‌بینیم `HTTP 503` است که هیچ نمی‌گوید.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any

TINY = {"stream": False, "options": {"num_predict": 8}}


@dataclass
class Probe:
    name: str
    ok: bool
    detail: str


def _request(url: str, payload: dict[str, Any] | None = None, timeout: float = 12.0) -> tuple[int, str]:
    data = json.dumps(payload).encode() if payload is not None else None
    req = urllib.request.Request(
        url, data=data, headers={"Content-Type": "application/json"},
        method="POST" if data is not None else "GET",
    )
    try:
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open(req, timeout=timeout) as resp:  # noqa: S310 - آدرس محلی
            return resp.status, resp.read().decode("utf-8", errors="replace")[:600]
    except urllib.error.HTTPError as exc:
        try:
            body = exc.read().decode("utf-8", errors="replace")[:600]
        except Exception:  # noqa: BLE001
            body = ""
        return exc.code, body
    except Exception as exc:  # noqa: BLE001
        return 0, f"{type(exc).__name__}: {exc}"


def _run(cmd: list[str], timeout: float = 8.0) -> str:
    exe = shutil.which(cmd[0])
    if not exe:
        return f"«{cmd[0]}» نصب نیست"
    try:
        out = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)  # noqa: S603
        return (out.stdout or out.stderr).strip()[:1200] or "(خروجی خالی)"
    except Exception as exc:  # noqa: BLE001
        return f"{type(exc).__name__}: {exc}"



def card_present() -> str:
    """آیا اصلاً کارت NVIDIA روی گذرگاه هست؟ (مستقل از درایور)"""
    for cmd in (["lspci"], ["lspci", "-nn"]):
        out = _run(cmd, timeout=6.0)
        if "نصب نیست" in out:
            continue
        rows = [line.split(": ", 1)[-1] for line in out.splitlines() if "nvidia" in line.lower()]
        if rows:
            return " | ".join(rows[:3])
        return "کارت NVIDIA در lspci دیده نشد"
    return "lspci نصب نیست"


def module_loaded() -> str:
    out = _run(["lsmod"], timeout=6.0)
    if "نصب نیست" in out:
        return "lsmod نصب نیست"
    rows = [line for line in out.splitlines() if line.startswith("nvidia")]
    return " | ".join(r.split()[0] for r in rows) or "ماژول nvidia لود نشده"


def driver_runtime() -> tuple[str, str]:
    """(نسخهٔ ماژولِ لود‌شده، خط‌های مهم کرنل) — اختلاف نسخه یعنی فقط ری‌استارت لازم است."""
    version = ""
    try:
        version = Path("/proc/driver/nvidia/version").read_text(encoding="utf-8").strip().splitlines()[0]
    except (OSError, IndexError):
        version = ""
    log = _run(["journalctl", "-k", "-n", "600", "--no-pager"], timeout=10.0)
    if "نصب نیست" in log or "No entries" in log:
        log = _run(["dmesg"], timeout=8.0)
    lines = [ln for ln in log.splitlines() if "nvidia" in ln.lower() or "nvrm" in ln.lower()]
    interesting = [ln for ln in lines
                   if any(k in ln.lower() for k in ("mismatch", "version", "fail", "error", "refused"))]
    return version, "\n".join((interesting or lines)[-5:])


def driver_hint() -> str:
    """دستور دقیق بعدی برای اینکه ۴۰۶۰ به ollama برسد."""
    bits: list[str] = []
    kernel = _run(["uname", "-r"], timeout=4.0).strip()
    dkms = _run(["dkms", "status"], timeout=8.0)
    if "nvidia" in dkms.lower() and "installed" in dkms.lower():
        kdm = [ln for ln in dkms.splitlines() if "nvidia" in ln.lower() and "installed" in ln.lower()]
        if kernel and not any(kernel in ln for ln in kdm):
            bits.append(f"درایور برای کرنل دیگری ساخته شده و کرنل فعلی {kernel} است → یک ری‌استارت")
    sb = _run(["mokutil", "--sb-state"], timeout=4.0)
    if "SecureBoot enabled" in sb:
        bits.append("Secure Boot روشن است؛ امضای ماژول nvidia باید تأیید شود (mokutil --import)")
    return " · ".join(bits)


def gpu_report() -> list[Probe]:
    """کارت گرافیک: هست؟ درایور دیده می‌شود؟ VRAM چقدر آزاد است؟ ollama از CUDA استفاده کرد؟"""
    probes: list[Probe] = []
    smi = _run(["nvidia-smi", "--query-gpu=name,memory.total,memory.used,driver_version",
                "--format=csv,noheader"], timeout=8.0)
    has_card = "MiB" in smi and "," in smi
    probes.append(Probe("کارت NVIDIA (nvidia-smi)", has_card, smi))

    if not has_card:
        card = card_present()
        mod = module_loaded()
        probes.append(Probe("کارت روی گذرگاه (lspci)", "nvidia" in card.lower(),
                            card if card else "lspci نصب نیست"))
        probes.append(Probe("ماژول درایور (lsmod)", "nvidia" in mod.lower(), mod))
        hint = driver_hint()
        if hint:
            probes.append(Probe("نکتهٔ درایور", False, hint))
        return probes

    try:
        row = smi.splitlines()[0]
        parts = [x.strip() for x in row.split(",")]
        total = float(parts[1].replace("MiB", "").strip())
        used = float(parts[2].replace("MiB", "").strip())
        free_gb = round((total - used) / 1024.0, 1)
        probes.append(Probe("VRAM آزاد", free_gb >= 3.0, f"{free_gb} GB آزاد از {round(total / 1024.0, 1)} GB"))
    except (IndexError, ValueError):
        free_gb = 0.0

    version, kern = driver_runtime()
    probes.append(Probe("نسخهٔ ماژول لود‌شده (/proc/driver/nvidia)", bool(version),
                        version or "نسخهٔ ماژول خوانده نشد"))
    probes.append(Probe("لاگ کرنل دربارهٔ nvidia", not kern.lower().count("mismatch"),
                        kern or "خط مرتبطی نبود"))

    logs = _run(["journalctl", "--user", "-u", "ollama", "-n", "200", "--no-pager"], timeout=8.0)
    if "No entries" in logs or "نصب نیست" in logs:
        logs = _run(["journalctl", "-u", "ollama", "-n", "200", "--no-pager"], timeout=8.0)
    low = logs.lower()
    gpu_lines = [line for line in logs.splitlines()
                 if any(k in line.lower() for k in ("cuda", "gpu", "nvidia", "vram", "library="))]
    used_gpu = "library=cuda" in low or "offload" in low and "cuda" in low
    no_gpu = "no compatible gpus" in low or "cpu only" in low
    probes.append(Probe(
        "ollama از GPU استفاده کرد",
        used_gpu and not no_gpu,
        ("\n".join(gpu_lines[-6:]) or "خط مرتبط با GPU در لاگ نبود"),
    ))
    return probes


def candidate_urls(current: str) -> list[str]:
    """همان پورت روی آدرس‌های مختلف: IPv4، localhost و IPv6 ممکن است به دو سرویس مختلف برسند."""
    from urllib.parse import urlparse

    parsed = urlparse(current)
    port = parsed.port or 11434
    out = [current]
    for host in ("127.0.0.1", "localhost", "[::1]", "0.0.0.0"):
        url = f"http://{host}:{port}"
        if url not in out:
            out.append(url)
    return out


def diagnose_hosts(urls: list[str], model: str) -> list[Probe]:
    """کدام آدرس واقعاً جواب می‌دهد: همان پورت، سه میزبان مختلف."""
    probes: list[Probe] = []
    for url in urls:
        code, body = _request(f"{url}/api/version", timeout=5.0)
        code2, body2 = _request(f"{url}/api/generate",
                                {"model": model, "prompt": "سلام", **TINY}, timeout=25.0)
        ok = code2 == 200
        detail = (f"version HTTP {code} {body[:60]} · generate HTTP {code2} {body2[:120]}")
        probes.append(Probe(url, ok, detail))
    return probes


def listeners(port: int = 11434) -> str:
    """چه کسی روی این پورت گوش می‌دهد (نشان می‌دهد دو سرویس وجود دارد)."""
    for cmd in (["ss", "-ltnp"], ["netstat", "-ltnp"]):
        out = _run(cmd, timeout=6.0)
        if "نصب نیست" in out:
            continue
        rows = [line for line in out.splitlines() if f":{port}" in line]
        return "\n".join(rows) if rows else out[:300]
    return "ss/netstat نصب نیست"


def diagnose(base_url: str, model: str) -> list[Probe]:
    """پنج گام: نسخه، فهرست مدل‌ها، تولید ساده، مسیر سازگار OpenAI، و لاگ سرویس."""
    base = base_url.rstrip("/")
    probes: list[Probe] = []

    code, body = _request(f"{base}/api/version")
    probes.append(Probe("نسخهٔ ollama", code == 200, body if code else body))

    code, body = _request(f"{base}/api/tags")
    has_model = model.split(":")[0] in body
    probes.append(Probe(f"مدل «{model}» در فهرست", code == 200 and has_model,
                        body[:300] if code == 200 else body))

    code, body = _request(f"{base}/api/generate", {"model": model, "prompt": "سلام", **TINY})
    probes.append(Probe("تولید متن (api/generate)", code == 200,
                        f"HTTP {code}: {body}" if code != 200 else body[:200]))

    code, body = _request(f"{base}/v1/chat/completions",
                          {"model": model, "max_tokens": 8, "stream": False,
                           "messages": [{"role": "user", "content": "سلام"}]})
    probes.append(Probe("مسیر سازگار OpenAI (v1/chat)", code == 200,
                        f"HTTP {code}: {body}" if code != 200 else body[:200]))

    host_probes = diagnose_hosts(candidate_urls(base), model)
    probes.extend(host_probes)

    ps = _run(["ollama", "ps"])
    probes.append(Probe("مدل‌های بارگذاری‌شده (ollama ps)", "NAME" in ps or "qwen" in ps, ps))

    logs = _run(["journalctl", "--user", "-u", "ollama", "-n", "15", "--no-pager"])
    if "نصب نیست" in logs or "No entries" in logs or not logs.strip():
        logs = _run(["journalctl", "-u", "ollama", "-n", "15", "--no-pager"])
    probes.append(Probe("لاگ سرویس ollama", bool(logs.strip()) and "No entries" not in logs, logs))
    proxies = {k: v for k, v in os.environ.items()
               if k.lower() in ("http_proxy", "https_proxy", "all_proxy", "no_proxy") and v}
    probes.append(Probe(
        "پروکسی محیط", not proxies,
        ("; ".join(f"{k}={v}" for k, v in proxies.items())
         + "  ← درخواست‌های محلی را می‌دزدد؛ حالا دور زده می‌شود" if proxies else "تنظیم نشده"),
    ))
    probes.append(Probe("چه کسی روی پورت گوش می‌دهد", True, listeners()))
    probes.extend(gpu_report())
    return probes


def best_url(probes: list[Probe]) -> str | None:
    """آدرسی که generate رویش جواب داده (اگر باشد)."""
    for p in probes:
        if p.name.startswith("http://") and p.ok:
            return p.name
    return None


def verdict(probes: list[Probe], model: str) -> str:
    """جملهٔ آخر: چه کاری واقعاً لازم است (اول کارت گرافیک، بعد آدرس)."""
    by_name = {p.name: p for p in probes}
    gpu_issue = _gpu_verdict(probes, model)
    url_issue = _url_verdict(probes, model)
    if gpu_issue and url_issue:
        return gpu_issue + " — و " + url_issue
    return gpu_issue or url_issue


MODEL_GB = (("72b", 40.0), ("32b", 19.0), ("14b", 9.0), ("7b", 5.3), ("8b", 5.6), ("3b", 2.0), ("1.5b", 1.0))


def model_vram_gb(model: str) -> float:
    """تخمین حجم مدل روی VRAM از نامش (همان عددی که ollama ps نشان می‌دهد)."""
    name = (model or "").lower()
    for tag, size in MODEL_GB:
        if tag in name:
            return size
    return 0.0


def _gpu_verdict(probes: list[Probe], model: str = "") -> str:
    card = next((p for p in probes if p.name.startswith("کارت NVIDIA")), None)
    vram = next((p for p in probes if p.name.startswith("VRAM")), None)
    on_gpu = next((p for p in probes if p.name.startswith("ollama از GPU")), None)
    if card and not card.ok:
        bus = next((p for p in probes if p.name.startswith("کارت روی گذرگاه")), None)
        mod = next((p for p in probes if p.name.startswith("ماژول درایور")), None)
        has_bus = bool(bus and bus.ok)
        if has_bus and mod and not mod.ok:
            return ("کارت روی گذرگاه هست ولی ماژول درایور لود نشده. به ترتیب: "
                    "`sudo modprobe nvidia && nvidia-smi`؛ اگر خطا داد "
                    "`sudo ubuntu-drivers autoinstall && sudo reboot`؛ بعد از بالا آمدن "
                    "`systemctl --user restart ollama` و `ollama ps` باید «100% GPU» بنویسد.")
        if has_bus:
            ver = next((p for p in probes if p.name.startswith("نسخهٔ ماژول")), None)
            kern = next((p for p in probes if p.name.startswith("لاگ کرنل")), None)
            if kern and "mismatch" in kern.detail.lower():
                return ("ماژول لود شده ولی نسخهٔ ماژول با کتابخانهٔ کاربر فاصله دارد (kernel: NVRM "
                        "version mismatch). یک ری‌استارت تمامش می‌کند؛ بعدش "
                        "`systemctl --user restart ollama` و `ollama ps`.")
            if ver and ver.ok:
                return (f"ماژول nvidia لود شده ({ver.detail}) ولی nvidia-smi جواب نمی‌دهد؛ یعنی کتابخانهٔ "
                        "کاربر با ماژول هم‌نسخه نیست. یک ری‌استارت بزن؛ اگر بعد از ری‌استارت هم بود: "
                        "`sudo ubuntu-drivers autoinstall`.")
            return ("کارت هست و ماژول لود شده ولی nvidia-smi جواب نمی‌دهد (نسخهٔ درایور/کتابخانه "
                    "نمی‌خواند). درایور را تازه کن: `sudo ubuntu-drivers autoinstall && sudo reboot`، "
                    "بعد `systemctl --user restart ollama`.")
        if bus is not None and "نصب نیست" in bus.detail:
            return ("برای دیدن کارت، ابزار pciutils لازم است: `sudo apt install pciutils` و بعد "
                    "`lspci | grep -i nvidia`؛ دیدن نام ۴۰۶۰ یعنی سخت‌افزار سالم است و مشکل فقط درایور است.")
        return ("کارتی روی گذرگاه دیده نشد؛ اگر ۴۰۶۰ داری، در بایوس/پورت درست است؟ "
                "`lspci | grep -i nvidia` را چک کن.")

    if card and card.ok and on_gpu and not on_gpu.ok:
        if vram and not vram.ok:
            return (f"کارت هست ولی VRAM آزاد کم است ({vram.detail})؛ مدل ۷b جا نمی‌شود. "
                    "مدل کوچک‌تر بگیر: `ollama pull qwen2.5:1.5b-instruct` و "
                    "`--model qwen2.5:1.5b-instruct --num-ctx 2048`، یا برنامه‌های VRAM‌گیر را ببند.")
        return ("کارت و درایور دیده می‌شوند ولی ollama روی CPU اجرا شد: ollama را به‌روز کن "
                "(`curl -fsSL https://ollama.com/install.sh | sh`) و سرویس را ری‌استارت کن.")
    vram = next((p for p in probes if p.name.startswith("VRAM")), None)
    if vram and vram.ok and model:
        try:
            free = float(vram.detail.split(" GB")[0])
        except (ValueError, IndexError):
            free = 0.0
        need = model_vram_gb(model)
        if need and free and free < need + 0.9:
            small = "qwen2.5:3b-instruct" if need > 3 else "qwen2.5:1.5b-instruct"
            return (f"کارت سالم است ولی {free:g} GB آزاد برای «{model}» (~{need:g} GB) تنگ است؛ "
                    f"اگر `ollama ps` کمتر از «100% GPU» نوشت، از «--model {small}» استفاده کن.")
    return ""


def _url_verdict(probes: list[Probe], model: str) -> str:
    by_name = {p.name: p for p in probes}
    working = best_url(probes)
    if working:
        ps = next((p for p in probes if p.name.startswith("مدل‌های بارگذاری‌شده")), None)
        note = ""
        if ps and "CPU" in ps.detail:
            note = " (مدل روی CPU اجرا می‌شود؛ کند است ولی کار می‌کند)"
        proxy = next((p for p in probes if p.name.startswith("پروکسی محیط")), None)
        extra = ""
        if proxy and not proxy.ok:
            extra = " (پروکسی سیستم دلیل ۵۰۳ روی 127.0.0.1 بود؛ حالا نادیده گرفته می‌شود)"
        return (f"مدل روی {working} جواب می‌دهد؛ استودیو را با «--ollama-url {working}» اجرا کن"
                f" یا این آدرس را در configs بگذار.{note}{extra}")
    gen = next((p for p in probes if p.name.startswith("تولید متن")), None)
    if gen and gen.ok:
        return "مدل سالم است؛ استودیو باید با مدل کار کند."

    oai = next((p for p in probes if p.name.startswith("مسیر سازگار")), None)
    if oai and oai.ok:
        return ("api/generate جواب نمی‌دهد ولی مسیر سازگار OpenAI کار می‌کند؛ "
                "استودیو با --openai کار می‌کند.")

    detail = (gen.detail if gen else "").lower()
    if "memory" in detail or "out of memory" in detail or "cuda" in detail:
        return ("مدل به حافظه نمی‌رسد. یک مدل کوچک‌تر نصب کن: "
                "`ollama pull qwen2.5:1.5b-instruct` و استودیو را با "
                "`--model qwen2.5:1.5b-instruct` اجرا کن.")
    if "no such file" in detail or "not found" in detail or "pull" in detail:
        return f"مدل کامل نیست؛ `ollama rm {model} && ollama pull {model}`."
    if by_name.get("نسخهٔ ollama") and not by_name["نسخهٔ ollama"].ok:
        return "سرویس ollama روی این پورت جواب نمی‌دهد؛ `systemctl --user restart ollama`."

    log = by_name.get("لاگ سرویس ollama")
    if log and log.ok:
        tail = " | ".join(line for line in log.detail.splitlines()[-4:])
        return f"خودِ ollama در لاگ گفته: {tail[:300]}"
    return ("۵۰۳ با بدنهٔ خالی یعنی runner بالا نمی‌آید. "
            f"`ollama rm {model} && ollama pull {model}` و بعد "
            "`systemctl --user restart ollama`؛ اگر بودجهٔ حافظه کم است مدل ۱.۵b را امتحان کن.")


def format_report(probes: list[Probe], conclusion: str) -> str:
    lines = []
    for p in probes:
        mark = "✅" if p.ok else "❌"
        detail = " ".join(str(p.detail).split())[:400]
        lines.append(f"  {mark} {p.name}: {detail}")
    lines.append("")
    lines.append(f"  نتیجه: {conclusion}")
    return "\n".join(lines)
