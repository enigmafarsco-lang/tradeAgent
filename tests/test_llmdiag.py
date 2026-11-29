"""عیب‌یابی مدل: باید بگوید چرا ۵۰۳ می‌آید، نه اینکه فقط ۵۰۳ را تکرار کند."""

from __future__ import annotations

import tradeagent.llmdiag as diag


def test_report_lists_every_probe_with_a_mark() -> None:
    probes = [diag.Probe("نسخهٔ ollama", True, "0.12.3"),
              diag.Probe("تولید متن (api/generate)", False, "HTTP 503: ")]
    text = diag.format_report(probes, "مدل به حافظه نمی‌رسد")
    assert "✅" in text and "❌" in text and "503" in text
    assert "نتیجه: مدل به حافظه نمی‌رسد" in text


def test_verdict_points_at_memory_when_that_is_the_reason() -> None:
    probes = [diag.Probe("نسخهٔ ollama", True, "ok"),
              diag.Probe("تولید متن (api/generate)", False, "HTTP 503: model requires more system memory")]
    text = diag.verdict(probes, "qwen2.5:7b-instruct")
    assert "حافظه" in text and "1.5b" in text


def test_verdict_says_healthy_when_generation_works() -> None:
    probes = [diag.Probe("تولید متن (api/generate)", True, "سلام")]
    assert "سالم" in diag.verdict(probes, "qwen2.5:7b-instruct")


def test_studio_stops_calling_a_dead_model_after_three_errors(tmp_path) -> None:
    import json
    from pathlib import Path

    from tradeagent.studio import Studio

    d = tmp_path / "logs"
    d.mkdir()
    base = 1_760_000_000_000
    lines = []
    price = 3600.0
    for sec in range(200 * 60):
        price += ((sec % 37) - 18) * 0.004
        lines.append(json.dumps({"ts": (base + sec * 1000) // 1000, "bid": price - 0.1, "ask": price + 0.1}))
    (d / "s1_ticks_XAUUSD_i_20261127.jsonl").write_text("\n".join(lines) + "\n", encoding="utf-8")

    calls = {"n": 0}

    def chat(messages):  # noqa: ANN001
        calls["n"] += 1
        raise RuntimeError("HTTP 503: Service Unavailable")

    studio = Studio(d, "XAUUSD_i", tmp_path / "st", chat=chat, flat_bp=0.0)
    studio.walk(limit=40)
    assert calls["n"] == 3                    # مدارشکن بعد از سه خطا
    assert studio.model_down is True
    assert all(p.source == "rule" for p in studio.preds)


def test_candidate_urls_cover_all_local_addresses() -> None:
    urls = diag.candidate_urls("http://127.0.0.1:11434")
    assert urls[0] == "http://127.0.0.1:11434"
    assert "http://localhost:11434" in urls
    assert "http://[::1]:11434" in urls
    assert len(urls) == len(set(urls))


def test_best_url_picks_the_host_that_answers() -> None:
    probes = [
        diag.Probe("http://127.0.0.1:11434", False, "HTTP 503"),
        diag.Probe("http://[::1]:11434", True, "HTTP 200"),
    ]
    assert diag.best_url(probes) == "http://[::1]:11434"
    assert "::1" in diag.verdict(probes, "qwen2.5:7b-instruct")


def test_verdict_notes_cpu_only_models() -> None:
    probes = [
        diag.Probe("http://127.0.0.1:11434", True, "HTTP 200"),
        diag.Probe("مدل‌های بارگذاری‌شده (ollama ps)", True,
                   "NAME ID SIZE PROCESSOR CONTEXT RUNNER UNTIL qwen 845 5.3GB 100% CPU 8192 llamacpp"),
    ]
    assert "CPU" in diag.verdict(probes, "qwen2.5:7b-instruct")


def test_gpu_verdict_when_the_card_is_invisible() -> None:
    probes = [diag.Probe("کارت NVIDIA (nvidia-smi)", False, "«nvidia-smi» نصب نیست")]
    text = diag._gpu_verdict(probes)
    assert "کارت" in text and ("lspci" in text or "درایور" in text)


def test_gpu_verdict_when_vram_is_too_small() -> None:
    probes = [
        diag.Probe("کارت NVIDIA (nvidia-smi)", True, "RTX 3050, 4096 MiB, 3800 MiB, 550.1"),
        diag.Probe("VRAM آزاد", False, "0.3 GB آزاد از 4.0 GB"),
        diag.Probe("ollama از GPU استفاده کرد", False, "no compatible GPUs"),
    ]
    text = diag._gpu_verdict(probes)
    assert "VRAM" in text and "1.5b" in text


def test_gpu_verdict_when_everything_is_fine() -> None:
    probes = [
        diag.Probe("کارت NVIDIA (nvidia-smi)", True, "RTX 4070, 12288 MiB, 1000 MiB, 550.1"),
        diag.Probe("VRAM آزاد", True, "11 GB آزاد"),
        diag.Probe("ollama از GPU استفاده کرد", True, "library=cuda"),
    ]
    assert diag._gpu_verdict(probes) == ""


def test_local_calls_never_go_through_the_environment_proxy(monkeypatch) -> None:
    """روی ماشین کاربر پروکسی سیستم، درخواست 127.0.0.1:11434 را می‌گرفت و ۵۰۳ می‌داد."""
    import http.server
    import json
    import socketserver
    import threading
    import urllib.request

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_POST(self):  # noqa: N802
            body = json.dumps({"message": {"content": "ok"}}).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *a):  # noqa: ANN002
            pass

    socketserver.TCPServer.allow_reuse_address = True
    srv = socketserver.TCPServer(("127.0.0.1", 0), Handler)      # پورت آزاد
    port = srv.server_address[1]
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    monkeypatch.setenv("http_proxy", "http://127.0.0.1:9")     # پروکسی مرده
    monkeypatch.setenv("no_proxy", "localhost")                # 127.0.0.1 عمداً بیرون

    try:
        from tradeagent.llm import http_post_json

        assert http_post_json(f"http://127.0.0.1:{port}/x", {}, {}, 3)["message"]["content"] == "ok"

        # با opener تازه (که پروکسی محیط را می‌بیند) باید شکست بخورد.
        # نکته: urlopen سراسری را اینجا صدا نمی‌زنیم چون یک بار ساخته و برای همیشه
        # پروکسیِ همان لحظه را نگه می‌دارد و تست‌های بعدی را خراب می‌کند.
        failed = False
        try:
            urllib.request.build_opener().open(f"http://127.0.0.1:{port}/", timeout=3)
        except Exception:  # noqa: BLE001
            failed = True
        assert failed, "بدون دور زدن پروکسی نباید جواب بدهد"
        monkeypatch.setattr(urllib.request, "_opener", None)
    finally:
        srv.shutdown()


def test_doctor_reports_proxy_environment(monkeypatch) -> None:
    monkeypatch.setenv("http_proxy", "http://10.0.0.1:8080")
    probes = diag.diagnose_hosts(["http://127.0.0.1:1"], "m")   # پورت بسته: فقط ساختار را می‌سنجیم
    assert probes and not probes[0].ok


def test_the_card_is_reported_even_when_the_driver_is_dead() -> None:
    """کارت ۴۰۶۰ هست؛ nvidia-smi جواب نمی‌دهد — پیام باید همین را بگوید، نه «کارت نداری»."""
    probes = [
        diag.Probe("کارت NVIDIA (nvidia-smi)", False,
                   "NVIDIA-SMI has failed because it couldn't communicate with the NVIDIA driver."),
        diag.Probe("کارت روی گذرگاه (lspci)", True, "VGA compatible controller: NVIDIA AD107M [RTX 4060]"),
        diag.Probe("ماژول درایور (lsmod)", False, "ماژول nvidia لود نشده"),
    ]
    text = diag._gpu_verdict(probes)
    assert "modprobe nvidia" in text and "restart ollama" in text


def test_a_loaded_driver_with_a_broken_smi_suggests_reinstall() -> None:
    probes = [
        diag.Probe("کارت NVIDIA (nvidia-smi)", False, "failed to communicate"),
        diag.Probe("کارت روی گذرگاه (lspci)", True, "NVIDIA GA104 [RTX 3060]"),
        diag.Probe("ماژول درایور (lsmod)", True, "nvidia | nvidia_modeset"),
    ]
    text = diag._gpu_verdict(probes)
    assert "ubuntu-drivers autoinstall" in text and "reboot" in text


def test_a_version_mismatch_is_answered_with_a_reboot() -> None:
    """modprobe موفق بود ولی smi مرده؛ کلاسیک‌ترین حالت بعد از آپدیت درایور."""
    probes = [
        diag.Probe("کارت NVIDIA (nvidia-smi)", False,
                   "NVIDIA-SMI has failed because it couldn't communicate with the NVIDIA driver."),
        diag.Probe("کارت روی گذرگاه (lspci)", True, "VGA compatible controller: NVIDIA AD107M [RTX 4060]"),
        diag.Probe("ماژول درایور (lsmod)", True, "nvidia | nvidia_uvm"),
        diag.Probe("نسخهٔ ماژول لود‌شده (/proc/driver/nvidia)", True,
                   "NVRM version: NVIDIA UNIX x86_64 Kernel Module  550.120"),
        diag.Probe("لاگ کرنل دربارهٔ nvidia", False,
                   "NVRM: API mismatch: the client has the version 550.54.14, but this kernel module has the version 550.120.0"),
    ]
    text = diag._gpu_verdict(probes)
    assert "ری‌استارت" in text and "mismatch" in text


def test_a_six_gig_card_is_warned_about_a_seven_b_model() -> None:
    """۴۰۵۰ لپ‌تاپ ۶GB دارد؛ ۷b با ctx کامل جا نمی‌شود و می‌ریزد روی CPU."""
    probes = [
        diag.Probe("کارت NVIDIA (nvidia-smi)", True, "RTX 4050 Laptop, 6141 MiB, 2 MiB, 595.99"),
        diag.Probe("VRAM آزاد", True, "4.9 GB آزاد از 6.0 GB"),
        diag.Probe("ollama از GPU استفاده کرد", True, "library=cuda"),
    ]
    text = diag._gpu_verdict(probes, "qwen2.5:7b-instruct")
    assert "qwen2.5:3b-instruct" in text
    assert diag._gpu_verdict(probes, "qwen2.5:1.5b-instruct") == ""
