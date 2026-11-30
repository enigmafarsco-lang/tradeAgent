"""رابط خط فرمان TradeAgent."""

from __future__ import annotations

import argparse
import json
import re
import shutil
import time
from pathlib import Path
from html import escape as html_escape
from typing import Any, Sequence

from . import __version__
from .config import DEFAULT_CONFIG, REPO_ROOT, Config
from .doctor import render_checks, run_doctor, summary
from .llm import LLMAdvisor
from .paper import Store
from .policy import describe
from .publish import Publisher
from .publish import Publisher
from .util import ensure_dir, setup_logging, utc_iso, utc_stamp


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="tradeagent",
        description="سیستم ۲۴/۷ تیک‌برداری + چرخه‌ی کاغذی هوش مصنوعی با گزارش گیت",
    )
    parser.add_argument("--config", default=None, help="مسیر فایل TOML (پیش‌فرض: configs/local.toml یا default)")
    parser.add_argument("--root", default=None, help="ریشه‌ی پروژه (پیش‌فرض: محل نصب)")
    parser.add_argument("--version", action="version", version=f"tradeagent {__version__}")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_init = sub.add_parser("init", help="ساخت پیکربندی محلی و پوشه‌ها")
    p_init.add_argument("--force", action="store_true", help="بازنویسی configs/local.toml")

    p_doctor = sub.add_parser("doctor", help="بررسی سلامت داده/انتشار/مدل")
    p_doctor.add_argument("--network", action="store_true", help="تست دسترسی remote گیت")
    p_doctor.add_argument("--json", action="store_true", help="خروجی JSON")

    p_cycle = sub.add_parser("cycle", help="اجرای یک چرخه")
    p_cycle.add_argument("--llm", action="store_true", help="این چرخه مدل صدا زده شود")
    p_cycle.add_argument("--no-publish", action="store_true", help="بدون پوش به گیت")
    p_cycle.add_argument("--dry-run-publish", action="store_true", help="فقط نوشتن، بدون کامیت")
    p_cycle.add_argument("--now", type=int, default=None, help="زمان یونیکس ساختگی (تست)")

    p_loop = sub.add_parser("loop", help="حلقه‌ی ۵ دقیقه‌ای (production)")
    p_loop.add_argument("--interval", type=int, default=None, help="ثانیه بین چرخه‌ها (پیش‌فرض 300)")
    p_loop.add_argument("--once", action="store_true", help="فقط یک چرخه، بعد خروج (برای تست اتصال)")
    p_loop.add_argument("--llm", action="store_true", help="مدل را حتی بدون دادهٔ تازه صدا بزن")
    p_loop.add_argument("--wait-ea", type=float, default=0, help="چند ثانیه برای وصل شدن اکسپرت صبر کن")

    p_demo = sub.add_parser("demo", help="اجرای نمونه با داده‌ی ساختگی، بدون متاتریدر")
    p_demo.add_argument("--cycles", type=int, default=6, help="تعداد چرخه")
    p_demo.add_argument("--step", type=int, default=300, help="فاصله‌ی ثانیه‌ای چرخه‌ها")
    p_demo.add_argument("--keep", action="store_true", help="پاک‌نکردن state موقت")

    sub.add_parser("status", help="وضعیت فعلی از ژورنال")
    p_report = sub.add_parser("report", help="مسیر آخرین گزارش")
    p_report.add_argument("--cat", action="store_true", help="چاپ متن گزارش")

    p_ticks = sub.add_parser("ticks", help="خلاصهٔ تیک‌های ذخیره‌شده (چند روز، چند تیک، بازهٔ قیمت)")
    p_ticks.add_argument("--symbol", default=None, help="نماد (پیش‌فرض: data.symbols)")
    p_ticks.add_argument("--json", action="store_true", help="خروجی JSON")

    p_replay = sub.add_parser("replay", help="بازپخش تیک‌ها: هر N ثانیه پیش‌بینی مدل + امتیاز + گزارش گرافیکی")
    p_replay.add_argument("--symbol", default=None, help="نماد (پیش‌فرض: data.symbols)")
    p_replay.add_argument("--step", type=int, default=300, help="هر چند ثانیه یک پیش‌بینی (پیش‌فرض ۳۰۰)")
    p_replay.add_argument("--horizon", type=int, default=300, help="افق پیش‌بینی به ثانیه (پیش‌فرض ۳۰۰)")
    p_replay.add_argument("--warmup", type=int, default=900, help="چند ثانیه داده قبل از اولین پیش‌بینی")
    p_replay.add_argument("--cost-bp", type=float, default=1.0, help="هزینهٔ رفت‌وبرگشت در bp")
    p_replay.add_argument("--limit", type=int, default=0, help="حداکثر تعداد پیش‌بینی (۰=همه)")
    p_replay.add_argument("--out", default="var/backtest", help="پوشهٔ خروجی گزارش")
    p_replay.add_argument("--publish", action="store_true", help="گزارش را روی شاخهٔ reports پوش کن")
    p_replay.add_argument("--fake", choices=["up", "down", "flat", "random", "momentum"], default=None,
                          help="پیش‌بینی‌کنندهٔ ساختگی/قاعده‌ای (تست بدون مدل)")
    p_replay.add_argument("--model", default=None, help="نام مدل ollama (پیش‌فرض: llm.ollama_model)")

    p_lab = sub.add_parser("lab", help="آزمایشگاه مدل آفلاین: تیک → کندل M1 → ویژگی → سنجش مدل‌ها + داشبورد")
    p_lab.add_argument("--symbol", default=None)
    p_lab.add_argument("--horizon", type=int, default=3, help="چند کندل M1 بعد پیش‌بینی شود (۲ تا ۳)")
    p_lab.add_argument("--flat-bp", type=float, default=3.0, help="کمتر از این حرکت = خنثی")
    p_lab.add_argument("--folds", type=int, default=5)
    p_lab.add_argument("--cost-bp", type=float, default=1.0)
    p_lab.add_argument("--epochs", type=int, default=250)
    p_lab.add_argument("--data", default=None, help="پوشهٔ داده (harvester یا logs با s1_ticks_*.jsonl)")
    p_lab.add_argument("--list", action="store_true", help="فقط نشان بده چه داده‌ای هست و از چه نمادی")
    p_lab.add_argument("--all", action="store_true", help="همهٔ نمادهای موجود در لاگ‌ها را بسنج و یک جدول بده")

    p_studio = sub.add_parser("studio", help="استودیو: ایجنت روی دادهٔ آفلاین جلو می‌رود + اپ زندهٔ چارت")
    p_studio.add_argument("--symbol", default=None)
    p_studio.add_argument("--data", default=None, help="پوشهٔ تیک‌ها یا logs (پیش‌فرض: جست‌وجو)")
    p_studio.add_argument("--step-min", type=int, default=1, help="هر چند دقیقه یک تصمیم")
    p_studio.add_argument("--horizon", type=int, default=3, help="افق: چند کندل M1 بعد")
    p_studio.add_argument("--limit", type=int, default=None, help="حداکثر چند تصمیم (برای آزمون سریع)")
    p_studio.add_argument("--flat-bp", type=float, default=3.0, help="کمتر از این حرکت = خنثی")
    p_studio.add_argument("--cost-bp", type=float, default=1.0, help="هزینهٔ فرضی هر معامله (bp)")
    p_studio.add_argument("--min-conf", type=float, default=0.0,
                          help="کمترین اطمینان برای باز کردن معاملهٔ کاغذی")
    p_studio.add_argument("--no-skip-frozen", action="store_true",
                          help="دقیقه‌های مرده (بازار بسته/قیمت ثابت) را هم حساب کن")
    p_studio.add_argument("--doctor", action="store_true",
                          help="فقط مدل را عیب‌یابی کن: چرا ollama جواب نمی‌دهد")
    p_studio.add_argument("--model", default=None, help="نام مدل ollama (مثلاً qwen2.5:1.5b-instruct)")
    p_studio.add_argument("--num-ctx", type=int, default=None,
                          help="اندازهٔ context مدل (کوچک‌تر = VRAM کمتر، مثلاً 2048)")
    p_studio.add_argument("--ollama-url", default=None,
                          help="آدرس ollama (مثلاً http://[::1]:11434 اگر IPv4 جواب نمی‌دهد)")
    p_studio.add_argument("--scan", action="store_true",
                          help="فقط بگو با این هزینه کدام افق جای سود دارد (بدون تصمیم‌گیری)")
    p_studio.add_argument("--rule", choices=["momentum", "trend"], default="momentum",
                          help="قاعدهٔ جایگزین مدل: momentum (۵ دقیقه) یا trend (۵ و ۱۵ دقیقه هم‌جهت)")
    p_studio.add_argument("--predictor", choices=["llm", "ml", "hybrid", "rule", "tsfm"],
                          default="llm",
                          help="چه کسی تصمیم بگیرد: مدل زبانی، مدل یادگیرنده، ترکیبی (یادگیرنده به "
                               "عنوان مشاور ایجنت)، قاعده، یا مدل بنیادی از پیش آموزش‌دیده (tsfm)")
    p_studio.add_argument("--tsfm", dest="tsfm", default=None,
                          help="کدام مدل از پیش آموزش‌دیده: chronos | chronos-base | chronos2 | "
                               "timesfm | moirai | moment | kronos | all (همهٔ نصب‌شده‌ها)")
    p_studio.add_argument("--gpu-fix", dest="gpu_fix", action="store_true",
                          help="مثل --gpu-check ولی یک بار خودش ماژول را لود می‌کند")
    p_studio.add_argument("--gpu-check", dest="gpu_check", action="store_true",
                          help="آیا CUDA آماده است؟ اگر نه، چرا و درمانش")
    p_studio.add_argument("--tsfm-only", dest="tsfm_only", action="store_true",
                          help="با --bench: فقط مدل‌های بنیادی را بسنج (بدون آموزش راه‌رونده)")
    p_studio.add_argument("--tsfm-list", dest="tsfm_list", action="store_true",
                          help="فهرست مدل‌های موجود، وضعیت نصب و دستور نصب هرکدام")
    p_studio.add_argument("--tsfm-model", dest="tsfm_model", default=None,
                          help="شناسهٔ مدل روی HuggingFace (مثلاً amazon/chronos-bolt-base)")
    p_studio.add_argument("--tsfm-margin", dest="tsfm_margin", type=float, default=0.55,
                          help="فقط وقتی مدل جهت بدهد که احتمال از این عدد بگذرد (پیش‌فرض ۰.۵۵؛ "
                               "۰.۶۵ = فقط نظرات محکم)")
    p_studio.add_argument("--tsfm-horizons", dest="tsfm_horizons", default="1,2,3",
                          help="افق‌هایی که مدل بنیادی در --bench سنجیده می‌شود (پیش‌فرض 1,2,3)")
    p_studio.add_argument("--tsfm-ctx", dest="tsfm_ctx", type=int, default=None,
                          help="طول پنجرهٔ ورودی مدل بنیادی (پیش‌فرض: خودِ مدل)")
    p_studio.add_argument("--tsfm-stride", dest="tsfm_stride", type=int, default=1,
                          help="هر چند کندل یک‌بار از مدل بپرس (۲ = سریع‌تر ولی درشت‌تر)")
    p_studio.add_argument("--tsfm-device", dest="tsfm_device", default=None,
                          help="cpu یا cuda (پیش‌فرض: خودکار — اگر کارت هست، cuda)")
    p_studio.add_argument("--history-count", dest="history_count", type=int, default=0,
                          help="چند کندل M1 از پل بخواه (پیش‌فرض ۶۰۰٬۰۰۰)")
    p_studio.add_argument("--history-pull", dest="history_pull", default=None,
                          help="تاریخ M1 را از پل trade-mcp بکش و در این مسیر CSV کن")
    p_studio.add_argument("--history-inspect", dest="history_inspect", default=None,
                          help="یک فایل .hcc را بشکاف: چیدمان رکورد، بارها، سربرگ")
    p_studio.add_argument("--history-where", dest="history_where", action="store_true",
                          help="پوشهٔ دادهٔ MT5 را از پل بپرس و تاریخ‌های موجود را نشان بده")
    p_studio.add_argument("--history", default=None,
                          help="CSV بارهای M1 (یا پوشه‌اش) از بروکر — دو سال تاریخ الپاری "
                               "به‌جای دو روز لاگ تیک")
    p_studio.add_argument("--tsfm-contiguous", dest="tsfm_contiguous", action="store_true",
                          help="فقط پنجره‌های بی‌شکاف: «۶۰ کندل بعد» واقعاً ۶۰ دقیقه باشد")
    p_studio.add_argument("--tsfm-regime", dest="tsfm_regime", action="store_true",
                          help="جدول رژیم نوسان: در کندل‌های پرنوسان آیا جهت مدل سود می‌دهد؟")
    p_studio.add_argument("--tsfm-selftest", dest="tsfm_selftest", action="store_true",
                          help="فقط نصب/کارت/سرعت مدل بنیادی را امتحان کن و برگرد")
    p_studio.add_argument("--bench", action="store_true",
                          help="بدون مدل زبانی: افق ۱ تا ۳ را با مدل یادگیرنده و مبناها بسنج")
    p_studio.add_argument("--target", choices=["dir", "move"], default="dir",
                          help="سؤال مدل: dir = جهت دو کندل بعد، move = آیا حرکت از آستانه بزرگ‌تر "
                               "می‌شود (با --move-bp)")
    p_studio.add_argument("--move-bp", dest="move_bp", type=float, default=8.0,
                          help="آستانهٔ حرکت بزرگ برای --target move (bp، پیش‌فرض ۸)")
    p_studio.add_argument("--move-p", dest="move_p", type=float, default=0.6,
                          help="کمترین احتمالی که مدل بزرگی باید بدهد تا معامله شود (پیش‌فرض ۰.۶)")
    p_studio.add_argument("--models", default=None,
                          help="مقایسهٔ چند مدل با کاما: qwen2.5:7b-instruct,qwen2.5:3b-instruct")
    p_studio.add_argument("--fresh", action="store_true",
                          help="کشِ پاسخ مدل را نادیده بگیر؛ هر تصمیم تازه از مدل پرسیده شود")
    p_studio.add_argument("--timeout", type=float, default=None,
                          help="مهلت هر فراخوانی مدل (ثانیه)؛ مدل محلی پیش‌فرض ۱۸۰")
    p_studio.add_argument("--max-calls-per-hour", dest="max_calls_per_hour", type=int, default=None,
                          help="سقف فراخوانی مدل در ساعت؛ ۰ = بدون سقف (پیش‌فرض مدل محلی)")
    p_studio.add_argument("--no-llm", action="store_true", help="بدون مدل: فقط قاعدهٔ تکانه")
    p_studio.add_argument("--serve", action="store_true", help="اپ را روی پورت بالا بیاور")
    p_studio.add_argument("--auto", action="store_true",
                          help="با --serve: کل تاریخ را خودت جلو برو (بدون منتظر ماندن برای دکمه‌ها)")
    p_studio.add_argument("--no-open", action="store_true", help="مرورگر را خودکار باز نکن")
    p_studio.add_argument("--warm", type=int, default=30, help="چند قدم قبل از باز شدن اپ برود")
    p_studio.add_argument("--port", type=int, default=8620)
    p_studio.add_argument("--out", default="var/studio")
    p_lab.add_argument("--out", default="var/lab")
    p_lab.add_argument("--serve", action="store_true", help="بعد از ساخت، داشبورد را روی پورت بالا بیاور")
    p_lab.add_argument("--port", type=int, default=8610)

    p_pub = sub.add_parser("publish-test", help="تست کامیت/پوش گزارش‌ها")
    p_pub.add_argument("--write", action="store_true", help="کامیت واقعی (پیش‌فرض: فقط بررسی کلون)")

    return parser


def load_config(args: argparse.Namespace) -> Config:
    root = Path(args.root).resolve() if args.root else REPO_ROOT
    if args.config:
        cfg = Config.load(args.config, root)
    else:
        local = root / "configs" / "local.toml"
        cfg = Config.load(local if local.exists() else None, root)
    return cfg


def cmd_init(cfg: Config, args: argparse.Namespace) -> int:
    target = cfg.root / "configs" / "local.toml"
    ensure_dir(target.parent)
    if target.exists() and not args.force:
        print(f"پیکربندی محلی از قبل هست: {target}")
    else:
        source = cfg.source or DEFAULT_CONFIG
        shutil.copyfile(source, target)
        print(f"ساخته شد: {target}  (از {source})")
    for name in ("var", "var/reports", "var/logs"):
        ensure_dir(cfg.root / name)
    print(
        "\nقدم‌های بعدی:\n"
        "  1) اکسپرت mt5/Experts/TickHarvester.mq5 را در متاتریدر کامپایل و اجرا کن\n"
        "  2) مسیر data.harvester_dir را در configs/local.toml بگذار\n"
        "  3) tradeagent doctor\n"
        "  4) tradeagent demo    # بدون متاتریدر هم کار می‌کند\n"
        "  5) tradeagent loop    # چرخه‌ی واقعی هر ۵ دقیقه"
    )
    return 0


def cmd_doctor(cfg: Config, args: argparse.Namespace) -> int:
    checks = run_doctor(cfg, network=args.network)
    if args.json:
        print(json.dumps(summary(checks), ensure_ascii=False, indent=2))
    else:
        print(render_checks(checks))
        counts = summary(checks)["counts"]
        print(f"\nخلاصه: {counts['ok']} سالم، {counts['warn']} هشدار، {counts['fail']} خطا")
    return 1 if any(c.status == "fail" for c in checks) else 0


def _runner(cfg: Config):
    from .loop import Runner

    return Runner(cfg)


def cmd_cycle(cfg: Config, args: argparse.Namespace) -> int:
    runner = _runner(cfg)
    result = runner.run_cycle(
        now_ts=args.now,
        force_llm=args.llm,
        publish=not args.no_publish,
        dry_run_publish=args.dry_run_publish,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


def cmd_loop(cfg: Config, args: argparse.Namespace) -> int:
    runner = _runner(cfg)
    if getattr(args, "once", False):
        try:
            result = runner.run_cycle(
                publish=True,
                force_llm=bool(getattr(args, "llm", False)),
                wait_ea_s=float(getattr(args, "wait_ea", 0) or 0),
            )
        except Exception as exc:  # noqa: BLE001 - یک چرخه نباید کل ابزار را با traceback بکشد
            import traceback

            print(
                json.dumps(
                    {
                        "ok": False,
                        "error": f"{type(exc).__name__}: {exc}",
                        "trace": traceback.format_exc()[-1200:],
                    },
                    ensure_ascii=False,
                    indent=2,
                )
            )
            return 1
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0 if result.get("ok") else 1
    return runner.run_forever(args.interval)


def cmd_ticks(cfg: Config, args: argparse.Namespace) -> int:
    from .loop import resolve_harvester_dir
    from .replay import summarize

    root = resolve_harvester_dir(cfg.path("data.harvester_dir", "~/mt5/MQL5/Files/harvester"))
    symbol = args.symbol or (cfg.symbols or ["XAUUSD_i"])[0]
    info = summarize(root, symbol)
    if args.json:
        print(json.dumps(info, ensure_ascii=False, indent=2))
        return 0
    print(f"  نماد: {info['symbol']} · {info['files']} فایل · {info['ticks']:,} تیک")
    print(f"  بازه: {info['from']} → {info['to']}")
    print(f"  قیمت: {info['low']} … {info['high']}")
    for day in info["days"]:
        print(f"    {day['file']}: {day['ticks']:,} تیک · {day['low']} … {day['high']}")
    return 0


def cmd_lab(cfg: Any, args: Any) -> int:
    from .lab import discover_tick_dirs, find_tick_files, probe_tick_file, run as run_lab

    symbol = args.symbol or (cfg.symbols or ["XAUUSD_i"])[0]

    if getattr(args, "list", False):
        dirs = discover_tick_dirs(symbol, [Path(args.data).expanduser()] if args.data else [])
        if not dirs:
            print("  پوشه‌ای با فایل‌های s1_ticks_*.jsonl پیدا نشد.")
            print("  با --data مسیر را بده، مثلاً: ./scripts/lab.sh --list --data ~/trade-mc/logs")
            return 1
        for d in dirs[:6]:
            files = sorted(d.glob("s1_ticks_*.jsonl"))
            symbols = sorted({f.name.split("_ticks_")[1].rsplit("_", 1)[0] for f in files if "_ticks_" in f.name})
            print(f"  {d}")
            print(f"    {len(files)} فایل · نمادها: {', '.join(symbols[:12])}")
            for f in files[:2]:
                print(f"    نمونه: {f.name} ({f.stat().st_size / 1e6:.1f}MB) کلیدها: {probe_tick_file(f).get('keys')}")
        return 0

    if getattr(args, "all", False):
        return cmd_lab_all(cfg, args)

    if args.data:
        root = Path(args.data).expanduser()
    else:
        root = Path("").resolve()      # جست‌وجو در کنار مخزن + مسیرهای رایج (trade-mc/logs)
    found = find_tick_files(root, symbol)
    # حتی وقتی --data می‌دهی، پوشه‌های logs زیرش را هم بگرد
    logs = [d for d in discover_tick_dirs(symbol, [root]) if str(d) != str(root)]
    print(f"═══ آزمایشگاه مدل: {symbol} · افق {args.horizon} کندل M1 ═══")
    if found:
        first = probe_tick_file(found[0])
        print(f"  داده: {len(found)} فایل {first.get('kind')} در {root}")
    if logs:
        sample = next(iter(sorted(logs[0].glob(f"s1_ticks_{symbol}*.jsonl"))), None) or \
            next(iter(sorted(logs[0].glob("s1_ticks_*.jsonl"))), None)
        keys = probe_tick_file(sample).get("keys") if sample else []
        print(f"  لاگ ربات: {logs[0]} ({len(list(logs[0].glob('s1_ticks_*.jsonl')))} فایل) کلیدها: {keys}")
    if not found and not logs:
        print("  داده‌ای پیدا نشد؛ با --data مسیر پوشهٔ تیک‌ها یا logs را بده.")

    data = run_lab(root, symbol, horizon=args.horizon, flat_bp=args.flat_bp, n_folds=args.folds,
                   cost_bp=args.cost_bp, epochs=args.epochs, out_dir=cfg.path(args.out, args.out),
                   serve=False, port=args.port)
    if not data.get("ok"):
        print("  " + str(data.get("error")))
        return 1

    print(f"  منبع: {data.get('source')}")
    print(f"  تیک: {data.get('ticks'):,} · بازه: {data.get('span')} · کندل M1: {data['candles_n']}")
    print(f"  نمونهٔ آموزش/آزمون: {data['samples']} در {data['folds_n']} فولد (افق {data['horizon']} کندل)")
    print("  ─" * 24)
    for row in data["summary"]:
        print(f"   {row['name']:<16} دقت {row['accuracy'] * 100:5.1f}%  "
              f"معامله {row['bets']:4d}  برد {row['win_pct']:5.1f}%  "
              f"خالص {row['net_bp']:+8.1f}bp  میانگین {row['avg_bp']:+.2f}bp")
    if data.get("verdict"):
        print("  ─" * 24)
        print(f"  نتیجه: {data['verdict']}")
    if data.get("importance"):
        top = ", ".join(i["feature"] for i in data["importance"][:6])
        print(f"  مهم‌ترین ویژگی‌ها: {top}")
    print(f"  گزارش: {data['html_path']}")
    print(f"  داشبورد: {'http://127.0.0.1:%d' % args.port if args.serve else 'با --serve بالا می‌آید'}")
    if args.serve:
        from .lab import serve_lab

        serve_lab(Path(data["html_path"]).parent, port=args.port)
    return 0


def cmd_lab_all(cfg: Any, args: Any) -> int:
    """همهٔ نمادهای موجود در لاگ ربات: یک ردیف برای هر نماد."""
    from .lab import discover_tick_dirs, run as run_lab, symbols_in_logs

    base = Path(args.data).expanduser() if args.data else Path("").resolve()
    dirs = discover_tick_dirs(args.symbol or "XAUUSD_i", [base] if args.data else [])
    if not dirs:
        dirs = [base] if base.is_dir() else []
    symbols = symbols_in_logs(dirs) or []
    if not symbols:
        print("  نمادی در لاگ‌ها پیدا نشد. با --data مسیر پوشهٔ لاگ را بده.")
        return 1
    print(f"═══ آزمایشگاه روی {len(symbols)} نماد · افق {args.horizon} کندل M1 ═══")
    print("   نماد            تیک     کندل   مدل%   قاعده%   خالص مدل   خالص قاعده   نتیجه")
    rows = []
    out_root = cfg.path(args.out, args.out)
    for sym in symbols:
        data = run_lab(base, sym, horizon=args.horizon, flat_bp=args.flat_bp, n_folds=args.folds,
                       cost_bp=args.cost_bp, epochs=args.epochs, out_dir=out_root / sym,
                       serve=False, port=args.port)
        if not data.get("ok"):
            print(f"   {sym:<14} —  {data.get('error')}")
            continue
        summary = {r["name"]: r for r in data["summary"]}
        model = summary.get("رگرسیون لجستیک", {})
        rule = summary.get("قاعدهٔ تکانه", {})
        best = data["summary"][0] if data["summary"] else {}
        print(f"   {sym:<14} {data['ticks'] or 0:>7,} {data['candles_n']:>6}  "
              f"{model.get('accuracy', 0) * 100:5.1f}%  {rule.get('accuracy', 0) * 100:5.1f}%  "
              f"{model.get('net_bp', 0):+9.1f}  {rule.get('net_bp', 0):+10.1f}   {best.get('name', '')}")
        rows.append((sym, data))
    if not rows:
        return 1
    index = out_root / "index.html"
    index.parent.mkdir(parents=True, exist_ok=True)
    links = "".join(
        f'<li><a href="{html_escape(sym)}/index.html">{html_escape(sym)}</a> — '
        f'{d["candles_n"]} کندل · {d.get("verdict", "")}</li>'
        for sym, d in rows
    )
    index.write_text(
        '<!doctype html><html lang="fa" dir="rtl"><meta charset="utf-8">'
        "<title>آزمایشگاه مدل — همهٔ نمادها</title>"
        "<body style=\"background:#0b1120;color:#e2e8f5;font-family:system-ui,Tahoma;padding:22px\">"
        f"<h1>آزمایشگاه مدل — {len(rows)} نماد</h1>"
        "<p style='color:#8ba0c7'>افق: " + str(args.horizon) + " کندل M1 · هزینه: "
        + str(args.cost_bp) + " bp</p><ul>" + links + "</ul></body></html>",
        encoding="utf-8",
    )
    print(f"  فهرست: {index}")
    return 0


def cmd_history_pull(cfg: Any, args: Any) -> int:
    """بارهای M1 را از پل می‌کشد و CSV می‌کند.

    خودِ درخواست بزرگ باعث می‌شود MT5 تاریخ را از سرور بروکر دانلود و در
    `Bases/.../history/` کش کند؛ پس چند بار تلاش می‌کنیم و بیشترین را نگه می‌داریم.
    """
    import datetime as _dt

    from .mcp_client import _as_text, mcp_from_config

    out = Path(args.history_pull).expanduser()
    symbol = args.symbol or "XAUUSD_i"
    want = int(getattr(args, "history_count", 0) or 600_000)
    client = mcp_from_config(cfg)
    if not client.command:
        print("  پل MCP تنظیم نشده (mcp.server_cmd).")
        return 1
    best: list[list[Any]] = []
    try:
        client.start()
        for attempt in range(1, 7):
            try:
                raw = client.call_tool("get_candles",
                                       {"symbol": symbol, "timeframe": "M1", "count": want})
            except Exception as exc:                 # noqa: BLE001
                print(f"  تلاش {attempt}: {type(exc).__name__}: {exc}")
                break
            text = _as_text(raw) if isinstance(raw, dict) else str(raw)
            rows = []
            try:
                payload = json.loads(text) if text.strip().startswith("{") else {}
            except json.JSONDecodeError:
                payload = {}
            if not payload and isinstance(raw, dict):
                payload = raw
            data = payload.get("data") if isinstance(payload, dict) else None
            if isinstance(data, list) and data:
                rows = data
            print(f"  تلاش {attempt}: {len(rows):,} کندل")
            if len(rows) > len(best):
                best = rows
            if len(rows) >= want * 0.95:
                break
    finally:
        client.close()
    if not best:
        print("  هیچ کندلی نیامد. اگر EA/Python سرور بالا نیست، اول `trade-mcp serve`.")
        return 1
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w", encoding="utf-8") as fh:
        fh.write("Date,Time,Open,High,Low,Close,TickVolume\n")
        for r in best:
            t = int(r[0])
            stamp = _dt.datetime.fromtimestamp(t, _dt.timezone.utc)
            fh.write(f"{stamp:%Y.%m.%d},{stamp:%H:%M},{r[1]},{r[2]},{r[3]},{r[4]},"
                     f"{int(float(r[5] or 0))}\n")
    a = _dt.datetime.fromtimestamp(int(best[0][0]), _dt.timezone.utc)
    b = _dt.datetime.fromtimestamp(int(best[-1][0]), _dt.timezone.utc)
    print(f"  ✅ {len(best):,} کندل M1 · {a:%Y-%m-%d} → {b:%Y-%m-%d} → {out}")
    print(f"  سنجش: HISTORY=\"{out}\" CONTIGUOUS=1 ./scripts/sweep-report.sh")
    return 0


def cmd_history_where(cfg: Any, args: Any) -> int:
    """پوشهٔ دادهٔ MT5 را از خود ترمینال می‌پرسد (trade-mcp: mt5_status → terminal_info)
    و می‌گوید چه تاریخی روی دیسک هست. مسیر ویندوزی را با پیشوند Wine ترجمه می‌کند."""
    import os

    from .history import windows_to_linux
    from .mcp_client import _as_text, mcp_from_config

    prefix = os.environ.get("MT5_WINEPREFIX") or str(Path.home() / "Wine")
    client = mcp_from_config(cfg)
    if not client.command:
        print("  پل MCP تنظیم نشده (mcp.server_cmd). با ``trade-mcp serve`` یا configs/local.toml.")
        return 1
    raw = None
    try:
        client.start()
        raw = client.call_tool("mt5_status", {})
    except Exception as exc:                     # noqa: BLE001
        print(f"  پل پاسخ نداد: {exc} → بدون پل هم دیسک را می‌گردم")
    text = _as_text(raw) if isinstance(raw, dict) else str(raw or "")

    def dig(obj: Any, key: str, depth: int = 0) -> Any:
        """هر جا در درخت پاسخ باشد (پاسخ‌ها گاهی رشتهٔ JSON تودرتو هستند)."""
        if depth > 5:
            return None
        if isinstance(obj, str):
            try:
                return dig(json.loads(obj), key, depth + 1) if obj.strip()[:1] in "{[" else None
            except json.JSONDecodeError:
                return None
        if isinstance(obj, dict):
            if key in obj and obj[key] not in (None, "", {}):
                return obj[key]
            for v in obj.values():
                got = dig(v, key, depth + 1)
                if got not in (None, "", {}):
                    return got
        if isinstance(obj, list):
            for v in obj:
                got = dig(v, key, depth + 1)
                if got not in (None, "", {}):
                    return got
        return None

    try:
        data = json.loads(text) if text.strip().startswith("{") else {}
    except json.JSONDecodeError:
        data = {}
    if not data:
        try:
            data = json.loads(text.split("\n", 1)[-1]) if "{" in text else {}
        except json.JSONDecodeError:
            data = {}
    company = dig(data, "company") or dig(raw, "company") or "?"
    build = dig(data, "build") or dig(raw, "build") or "?"
    print(f"  ترمینال: {company} · build {build}")
    win = str(dig(data, "data_path") or dig(raw, "data_path") or "")
    if not win:
        m = re.search(r'"data_path"\s*:\s*"([^"]+)"', text)
        win = m.group(1) if m else ""
    if not win:
        # پل نبود؛ روی دیسک بگرد (پیشوند فعلی، .wine و درایو ویندوز اگر هست)
        from .history import scan_mt5_histories

        roots = [prefix, Path.home() / ".wine", "/mnt/c/Users", Path.home()]
        found = scan_mt5_histories(roots)
        if not found:
            from .history import find_symbol_data

            hits = find_symbol_data(roots, (args.symbol or "XAUUSD_i").split("_")[0])
            if hits:
                import datetime as _dt

                print("  هیچ *.hcc نبود؛ ولی MT5 این چیزها را برای طلا نوشته:")
                for h_ in hits[:10]:
                    when = _dt.datetime.fromtimestamp(h_["newest"]).strftime("%Y-%m-%d")
                    print(f"  · {h_['dir']} · {h_['files']} فایل · {h_['mb']}MB · "
                          f"{'/'.join(h_['kinds'])} · آخرین {when}")
                best_ = next((h_ for h_ in hits if ".hcc" in h_["kinds"]), None)
                if best_:
                    print(f"    HISTORY={best_['dir']}")
            else:
                print("  روی دیسک هیچ اثری از تاریخ طلا نیست (نه .hcc، نه .tkc).")
                print("  در MT5 چارت XAUUSD_i را روی M1 بگذار و با Home عقب برو، بعد دوباره.")
            client.close()
            return 0
        for f in found:
            print(f"  · {f['server']}/{f['symbol']}: {len(f['files'])} فایل · {f['mb']}MB · "
                  f"{', '.join(f['files'][:6])}")
            print(f"    HISTORY={f['dir']}")
        client.close()
        return 0
    if not win:
        print("  data_path از پل نیامد (EA قدیمی؟). مسیر را دستی: --history <csv>")
        client.close()
        return 1
    print(f"  DATA_PATH={win}")
    local = windows_to_linux(win, prefix)
    print(f"  روی لینوکس: {local}")
    if not local or not local.exists():
        print("  این پوشه روی این پیشوند نیست. MT5_WINEPREFIX را درست بده.")
        client.close()
        return 1
    bases = local / "bases"
    if not bases.is_dir():
        print("  پوشهٔ bases نیست → ترمینال هیچ تاریخی دانلود نکرده.")
        client.close()
        return 0
    files = 0
    for srv in sorted(bases.glob("*")):
        hist = srv / "history"
        if not hist.is_dir():
            continue
        for sym in sorted(hist.glob("*")):
            hccs = sorted(sym.glob("*.hcc"))
            if not hccs:
                continue
            size = sum(f.stat().st_size for f in hccs) / 1e6
            files += len(hccs)
            names = ", ".join(f.name for f in hccs[:6])
            print(f"  · {srv.name}/{sym.name}: {len(hccs)} فایل · {size:.1f}MB · {names}")
    if not files:
        print("  هیچ .hcc نیست → ترمینال تاریخ کندلی ذخیره نکرده (چارت را عقب ببر).")
    client.close()
    return 0


def _vol_series(cands: Any, lookback: int = 60) -> list[float]:
    import math

    out = [0.0] * len(cands)
    rets = [0.0] + [(cands[i].close - cands[i - 1].close) / cands[i - 1].close * 1e4
                    for i in range(1, len(cands)) if cands[i - 1].close]
    for i in range(lookback, len(cands)):
        seg = rets[i - lookback + 1:i + 1]
        m = sum(seg) / len(seg)
        out[i] = math.sqrt(sum((x - m) ** 2 for x in seg) / len(seg))
    return out


def _regime_rows(tbl: dict, cands: Any, horizon: int, cost_bp: float) -> list[dict]:
    """در کندل‌های پرنوسان، جهت مدل بهتر می‌شود؟ مدل با کنترل هم‌سان در همان третیل سنجیده می‌شود."""
    vol = _vol_series(cands)
    keys = [i for i, v in tbl.items() if v.get("direction") and vol[i] > 0]
    if len(keys) < 60:
        return []
    order = sorted(keys, key=lambda i: vol[i])
    third = len(order) // 3
    rows = []
    for name, part in (("کم‌نوسان", order[:third]), ("میان", order[third:2 * third]),
                      ("پرنوسان", order[2 * third:])):
        sub = {i: tbl[i] for i in part}
        m = _hac_stats(sub, cands, horizon, cost_bp)
        same = {i: {"direction": "up"} for i in part}
        c = _hac_stats(same, cands, horizon, cost_bp)
        rows.append({"name": name, "n": m["n"], "model_bp": m["net_bp"], "model_t": m["t"],
                     "ctrl_bp": c["net_bp"], "ctrl_t": c["t"]})
    return rows


def _naive_vol_auc(cands: Any, horizon: int, move_bp: float = 8.0,
                   lookback: int = 60) -> dict:
    """کنترل برای AUC حرکت بزرگ: آیا نوسان سادهٔ ۶۰ کندل گذشته همین را می‌دهد؟
    اگر بله، مدل چیزی به «نوسان خوشه‌ای می‌ماند» اضافه نکرده."""
    import math

    rets = [(cands[i].close - cands[i - 1].close) / cands[i - 1].close * 1e4
            for i in range(1, len(cands)) if cands[i - 1].close]
    tbl: dict[int, dict] = {}
    for i in range(lookback, len(cands) - horizon):
        seg = rets[i - lookback:i]
        m = sum(seg) / len(seg)
        tbl[i] = {"spread_bp": math.sqrt(sum((x - m) ** 2 for x in seg) / len(seg))}
    return _band_auc(tbl, cands, horizon, move_bp)


def _half_stats(tbl: dict, cands: Any, horizon: int, cost_bp: float) -> dict:
    """نیمهٔ اول و دوم نمونه جدا — لبه‌ای که فقط در یک نیمه باشد، لبه نیست."""
    import math

    pnl: list[float] = []
    for i in sorted(tbl):
        if not tbl[i].get("direction"):
            continue
        move = (cands[i + horizon].close - cands[i].close) / cands[i].close * 1e4
        sign = 1.0 if tbl[i]["direction"] == "up" else -1.0
        pnl.append(sign * move - cost_bp)
    if len(pnl) < 40:
        return {"n1": 0, "bp1": 0.0, "t1": 0.0, "n2": 0, "bp2": 0.0, "t2": 0.0}
    mid = len(pnl) // 2

    def stat(xs: list[float]) -> tuple[int, float, float]:
        n = len(xs)
        if n < 5:
            return n, 0.0, 0.0
        m = sum(xs) / n
        var = sum((x - m) ** 2 for x in xs) / max(1, n - 1)
        sd = math.sqrt(var)
        t = m / (sd / math.sqrt(n)) if sd > 1e-9 else 0.0
        return n, round(m, 2), round(max(-99.0, min(99.0, t)), 2)

    n1, b1, t1 = stat(pnl[:mid])
    n2, b2, t2 = stat(pnl[mid:])
    return {"n1": n1, "bp1": b1, "t1": t1, "n2": n2, "bp2": b2, "t2": t2}


def _band_auc(tbl: dict, cands: Any, horizon: int, move_bp: float = 8.0) -> dict:
    """آیا مدل می‌داند «کِی حرکت بزرگ می‌شود»؟ رتبه‌بندی با پهنای بازهٔ ۸۰٪.
    AUC ۰.۵ = نمی‌داند، بالای ۰.۶ = می‌داند. (جهت را نمی‌داند؛ این سؤال جداست.)"""
    rows = []
    for i, v in tbl.items():
        if "spread_bp" not in v:
            return {"auc": None, "base_pct": None, "n": 0}
        rows.append((v["spread_bp"], abs(cands[i + horizon].close - cands[i].close)
                     / cands[i].close * 1e4))
    n = len(rows)
    if n < 30:
        return {"auc": None, "base_pct": None, "n": n}
    pos = sum(1 for _, m in rows if m > move_bp)
    neg = n - pos
    if not pos or not neg:
        return {"auc": None, "base_pct": round(100.0 * pos / n, 1), "n": n}
    order = sorted(range(n), key=lambda k: rows[k][0])
    ranks = [0.0] * n
    k = 0
    while k < n:                                   # رتبهٔ مساوی = میانگین رتبه‌ها
        j = k
        while j + 1 < n and rows[order[j + 1]][0] == rows[order[k]][0]:
            j += 1
        avg = (k + 1 + j + 1) / 2.0
        for slot in range(k, j + 1):
            ranks[order[slot]] = avg
        k = j + 1
    s_pos = sum(ranks[k] for k in range(n) if rows[k][1] > move_bp)
    auc = (s_pos - pos * (pos + 1) / 2.0) / (pos * neg)
    return {"auc": round(auc, 3), "base_pct": round(100.0 * pos / n, 1), "n": n}


def _gap_profile(cands: Any) -> dict:
    """چقدر داده پیوسته است؟ اگر «۶۰ کندل بعد» در واقع چند روز بعد باشد، هر عددی
    که از آن در بیاید بی‌معنی است."""
    steps = [b.t - a.t for a, b in zip(cands, cands[1:])]
    if not steps:
        return {"n": 0}
    steps_sorted = sorted(steps)
    med = steps_sorted[len(steps_sorted) // 2]
    good = sum(1 for s in steps if s == 60)
    return {"n": len(steps), "median_s": med, "pct_60": round(100.0 * good / len(steps), 1),
            "max_s": max(steps)}


def _contiguous(cands: Any, ctx: int, horizon: int) -> set[int]:
    """اندیس‌هایی که هم پنجرهٔ گذشته و هم افق آینده‌شان بدون شکاف است."""
    n = len(cands)
    ok = set()
    step = [b.t - a.t for a, b in zip(cands, cands[1:])]      # step[i] = t[i+1]-t[i]
    run = 0                                                    # چند گام ۶۰ ثانیه‌ای پشت‌سرهم
    back_ok = [False] * n
    for i in range(n):
        back_ok[i] = run >= ctx - 1
        run = run + 1 if (i < n - 1 and step[i] == 60) else 0
    for i in range(ctx - 1, n - horizon):
        if not back_ok[i]:
            continue
        if all(step[i + k] == 60 for k in range(horizon)):
            ok.add(i)
    return ok


def _hac_stats(tbl: dict, cands: Any, horizon: int, cost_bp: float) -> dict:
    """همهٔ تصمیم‌ها را نگه می‌دارد ولی هم‌بستگی سریالی را در خطای معیار حساب می‌کند
    (Newey–West). دورانداختن ۹۸٪ نمونه (روش بدون هم‌پوشانی) قدرت آزمون را می‌کُشد."""
    import math

    rows: list[float] = []
    for i in sorted(tbl):
        if not tbl[i].get("direction"):
            continue
        move = (cands[i + horizon].close - cands[i].close) / cands[i].close * 1e4
        sign = 1.0 if tbl[i]["direction"] == "up" else -1.0
        rows.append(sign * move - cost_bp)
    n = len(rows)
    if n < 3:
        return {"n": n, "net_bp": round(sum(rows) / n, 2) if n else 0.0, "t": 0.0}
    mean = sum(rows) / n
    dev = [x - mean for x in rows]
    lag = max(1, min(horizon, n - 1))
    var = sum(d * d for d in dev) / n
    for k in range(1, lag + 1):
        cov = sum(dev[t] * dev[t - k] for t in range(k, n)) / n
        var += 2.0 * (1.0 - k / (lag + 1.0)) * cov
    se = math.sqrt(max(var, 1e-12) / n)
    t = mean / se if se > 0 else 0.0
    return {"n": n, "net_bp": round(mean, 2), "t": round(max(-99.0, min(99.0, t)), 2)}


def _nonoverlap_stats(tbl: dict, cands: Any, horizon: int, cost_bp: float) -> dict:
    """فقط تصمیم‌هایی که افقشان هم‌پوشانی ندارد؛ pnl هر معامله و t واقعی."""
    import math

    kept: list[int] = []
    last = -10 ** 9
    for i in sorted(tbl):
        if not tbl[i].get("direction"):
            continue
        if i - last >= horizon:
            kept.append(i)
            last = i
    if not kept:
        return {"n": 0, "hit_pct": 0.0, "net_bp": 0.0, "t": 0.0}
    pnls, hits = [], []
    for i in kept:
        move = (cands[i + horizon].close - cands[i].close) / cands[i].close * 1e4
        sign = 1.0 if tbl[i]["direction"] == "up" else -1.0
        pnls.append(sign * move - cost_bp)
        hits.append((move > 0) == (sign > 0))
    n = len(kept)
    mean = sum(pnls) / n
    var = sum((x - mean) ** 2 for x in pnls) / max(1, n - 1)
    sd = math.sqrt(var)
    t = mean / (sd / math.sqrt(n)) if sd > 1e-6 else 0.0
    t = max(-99.0, min(99.0, t))          # پراکندگی صفر = t بی‌معنا، نه بی‌نهایت
    return {"n": n, "hit_pct": round(100.0 * sum(hits) / n, 1),
            "net_bp": round(mean, 2), "t": round(t, 2)}


def _bench_tsfm_zoo(cands: Any, args: Any) -> int:
    """سنجش مدل‌های بنیادی روی همان کندل‌ها — یک جدول برای هر مدل × افق."""
    from .ml import breakeven_table, score
    from .tsfm import gpu_report

    # مدل‌های بنیادی از پیش آموزش‌دیده — همان سنجش، مدل دیگر
    want_tsfm = bool(getattr(args, "tsfm", None)) or args.predictor == "tsfm"
    if want_tsfm:
        from .tsfm import (ZOO, build_forecaster, free_gpu, installed, spec, torch_info,
                           tsfm_table)

        info = torch_info()
        requested = getattr(args, "tsfm", None) or "chronos"
        if requested == "all":
            kinds = list(ZOO)
        else:                                   # فهرست ویرگولی هم قبول است
            kinds = [k.strip() for k in str(requested).split(",") if k.strip()]
            unknown = [k for k in kinds if k not in ZOO]
            if unknown:
                print(f"  مدل ناشناخته: {', '.join(unknown)} — یکی از: {', '.join(ZOO)}")
                return 2
        if not info.get("ok"):
            print(f"  مدل بنیادی: {info.get('why')} → ./scripts/install-tsfm.sh")
            return 0
        if not info.get("cuda") and str(getattr(args, "tsfm_device", "") or "").lower() != "cpu":
            # روی CPU سه ساعت طول می‌کشد و او برای GPU پول داده؛ بی‌صدا نمی‌رویم
            print(f"  {gpu_report()}")
            return 2
        print(f"  دستگاه: {info.get('name')} ({info.get('device')}) · torch {info.get('torch')}")
        try:
            horizons = [int(x) for x in str(getattr(args, "tsfm_horizons", "1,2,3")).split(",")
                        if x.strip()]
        except ValueError:
            horizons = [1, 2, 3]
        prof = _gap_profile(cands)
        print(f"  پیوستگی داده: {prof.get('pct_60')}% فاصله‌ها ۶۰ ثانیه · "
              f"میانه {prof.get('median_s')}s · بزرگ‌ترین {prof.get('max_s')}s")
        print("  | مدل | افق | نمونه | دقت جهت‌دار | لازم برای سربه‌سر | فاصله | "
              "خالص bp/معامله · t (HAC) | بدون هم‌پوشانی | خنثی | ثانیه |")
        print("  | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |")
        for h in horizons:
            # کنترل: «همیشه بالا» با همان افق و همان هزینه — اگر مدل از این جلو نزند،
            # آنچه دیده‌ای دریفت بازار بوده، نه دانستن مدل.
            base_tbl = {i: {"direction": "up", "p_up": 1.0}
                        for i in range(0, len(cands) - h)}
            bh = _hac_stats(base_tbl, cands, h, args.cost_bp)
            bn = _nonoverlap_stats(base_tbl, cands, h, args.cost_bp)
            bwall = breakeven_table(cands, (h,), cost_bp=args.cost_bp)
            bneed = bwall[0]["breakeven_pct"] if bwall else None
            bhit = round(100.0 * sum(1 for i in base_tbl
                                     if cands[i + h].close > cands[i].close) / max(1, len(base_tbl)), 1)
            bgap = f"{bneed - bhit:+.1f}" if bneed is not None else "—"
            print(f"  | «همیشه بالا» (کنترل) | {h} | {len(base_tbl)} | {bhit}% | "
                  f"{bneed if bneed is not None else '—'}% | {bgap} | "
                  f"{bh['net_bp']:+.2f}bp | {bh['t']:+.2f} ({bh['n']}) | "
                  f"{bn['net_bp']:+.2f}bp · t {bn['t']:+.2f} · {bn['n']} معامله | — | — |")
            nv = _naive_vol_auc(cands, h)
            nv_s = f"{nv['auc']} (پایه {nv['base_pct']}%)" if nv["auc"] is not None else "—"
            print(f"  | «نوسان ساده» (کنترل) | {h} | {nv['n']} | — | — | — | — | — | — | "
                  f"{nv_s} | — | — |")
        done_any = False
        for kind in kinds:
            try:
                sp = spec(kind)
            except RuntimeError as exc:
                print(f"  | {kind} | — | — | {exc} | — | — | — | — |")
                continue
            if kind == "moment" and requested == "all":
                print(f"  | moment | — | — | رد شد: {spec(kind)['note']} | — | — | — | — |")
                continue
            ok, why = installed(kind)
            if not ok:
                print(f"  | {kind} | — | — | نصب نیست — {why} | — | — | — | — |")
                continue
            try:
                forecaster = build_forecaster(kind, getattr(args, "tsfm_model", None),
                                              getattr(args, "tsfm_device", None))
            except Exception as exc:                    # noqa: BLE001
                print(f"  | {kind} | — | — | بار نشد: {str(exc)[:60]} | — | — | — | — |")
                continue
            ctx = getattr(args, "tsfm_ctx", None) or sp["context"]
            for h in horizons:
                t0 = time.time()
                allow = None
                if getattr(args, "tsfm_contiguous", False):
                    allow = _contiguous(cands, ctx, h)
                    if not allow:
                        print(f"  | {kind} | {h} | — | پنجرهٔ پیوستهٔ {ctx}+{h} کندلی نیست "
                              f"(داده شکاف دارد) | — | — | — | — |")
                        continue
                try:
                    tbl = tsfm_table(cands, h, forecaster, ctx=ctx,
                                     stride=max(1, getattr(args, "tsfm_stride", 1)),
                                     margin=getattr(args, "tsfm_margin", 0.55),
                                     batch=int(sp.get("batch", 16)), source=kind,
                                     allow=allow)
                except Exception as exc:              # noqa: BLE001
                    # یک مدل خراب نباید کل جدول را بترکاند؛ فقط ردیف خودش را می‌بندد.
                    print(f"  | {kind} | {h} | — | {type(exc).__name__}: "
                          f"{str(exc)[:50]} | — | — | — | — |")
                    break
                if not tbl:
                    print(f"  | {kind} | {h} | — | پنجرهٔ کافی نیست ({ctx}) | — | — | — | — |")
                    continue
                preds = [{"i": i, "direction": v["direction"], "p_up": v["p_up"],
                          "actual_up": (cands[i + h].close > cands[i].close),
                          "actual_bp": v.get("actual_bp", 0.0)} for i, v in tbl.items()]
                sc = score(preds, cands, h, args.cost_bp)
                secs = round(time.time() - t0, 1)
                wall = breakeven_table(cands, (h,), cost_bp=args.cost_bp)
                need = wall[0]["breakeven_pct"] if wall else None
                gap = round(need - sc["hit_pct"], 1) if need is not None else None
                gap_s = (f"{gap:+.1f}{' ✅' if gap is not None and gap <= 0 else ''}"
                         if gap is not None else "—")
                hac = _hac_stats(tbl, cands, h, args.cost_bp)
                no = _nonoverlap_stats(tbl, cands, h, args.cost_bp)
                hac_s = f"{hac['net_bp']:+.2f}bp | {hac['t']:+.2f} ({hac['n']})"
                # کنترل هم‌سان: روی همان کندل‌هایی که مدل تصمیم گرفته، «همیشه بالا» چه می‌کرد؟
                # اگر مدل فقط «شورت‌باز» باشد، در بازار نزولی سود می‌دهد بی‌آنکه چیزی بداند؛
                # پس هر دو کنترل هم‌سان (همیشه بالا و همیشه پایین) را کنار هم می‌گذاریم.
                idx = [i for i, v in tbl.items() if v.get("direction")]
                up = _hac_stats({i: {"direction": "up"} for i in idx}, cands, h, args.cost_bp)
                dn = _hac_stats({i: {"direction": "down"} for i in idx}, cands, h, args.cost_bp)
                mc_s = (f"↑ {up['net_bp']:+.2f} (t {up['t']:+.2f}) · ↓ {dn['net_bp']:+.2f} "
                        f"(t {dn['t']:+.2f})" if idx else "—")
                no_s = (f"{no['net_bp']:+.2f}bp · t {no['t']:+.2f} · {no['n']} معامله"
                        if no["n"] else "—")
                hs = _half_stats(tbl, cands, h, args.cost_bp)
                hs_s = (f"{hs['bp1']:+.2f}bp · t {hs['t1']:+.2f} ({hs['n1']}) | "
                        f"{hs['bp2']:+.2f}bp · t {hs['t2']:+.2f} ({hs['n2']})"
                        if hs["n1"] else "— | —")
                print(f"  | {kind} | {h} | {sc['n']} | **{sc['hit_pct']}%** "
                      f"({sc['directional']}) | {need}% | {gap_s} | {hac_s} | {mc_s} | {hs_s} | "
                      f"{no_s} | {secs} |")
                if getattr(args, "tsfm_regime", False):
                    reg = _regime_rows(tbl, cands, h, args.cost_bp)
                    if reg:
                        print(f"  · رژیم نوسان {kind} h{h}:")
                        for r in reg:
                            print(f"    | {r['name']} | {r['n']} | مدل {r['model_bp']:+.2f}bp "
                                  f"(t {r['model_t']:+.2f}) | کنترل {r['ctrl_bp']:+.2f}bp "
                                  f"(t {r['ctrl_t']:+.2f}) |")
                done_any = True
            # مدل بعدی روی همان کارت جا شود، نه اینکه با OOM رد شود
            del forecaster
            free_gpu()
        if not done_any:
            print("  هیچ مدلی نصب نبود. با `./scripts/studio.sh --tsfm-list` ببین چه چیزی "
                  "نصب است و با ./scripts/install-tsfm.sh <نام> نصب کن.")
        print("  «لازم» از دیوار ریاضی می‌آید و به مدل کاری ندارد؛ اگر مدل به آن نرسید، "
              "همان داستان همیشگی است.")
        return 0


def cmd_studio(cfg: Any, args: Any) -> int:
    """ایجنت کندل‌به‌کندل روی داده جلو می‌رود و اپ زنده نشان می‌دهد."""
    import threading

    from .lab import discover_tick_dirs, find_tick_files, probe_tick_file
    from .llm import LLMAdvisor
    from .studio import Studio, serve

    import sys

    try:                                     # خروجی خط‌به‌خط، تا در فایل هم زنده دیده شود
        sys.stdout.reconfigure(line_buffering=True)
    except (AttributeError, ValueError):
        pass

    symbol = args.symbol or (cfg.symbols or ["XAUUSD_i"])[0]
    root = Path(args.data).expanduser() if args.data else Path("").resolve()
    out_dir = cfg.path(args.out, args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    # var/ در .gitignore است؛ گزارش‌ها باید جایی بروند که `git status` ببیندشان —
    # ولی اجرای آزمایشی روی دادهٔ بیرون مخزن حق ندارد گزارش واقعی را بازنویسی کند
    # همیشه همان‌جا که git می‌بیند (خودِ فایل‌ها gitignore شده‌اند تا ناخواسته کامیت نشوند)
    report_dir = cfg.root / "reports" / "studio"

    if getattr(args, "gpu_check", False) or getattr(args, "gpu_fix", False):
        from .tsfm import gpu_report, torch_info, try_gpu_fix

        if getattr(args, "gpu_fix", False) and not torch_info().get("cuda"):
            # نردبان ترمیم (رمز sudo را خودش یک بار می‌پرسد، بی‌رمز گیر نمی‌کند)
            import subprocess                            # noqa: PLC0415

            script = Path(__file__).resolve().parents[2] / "scripts" / "gpu-recover.sh"
            if script.exists():
                subprocess.run(["bash", str(script)], check=False)
            else:
                print(f"  تلاش ترمیم: {try_gpu_fix()}")
        print(f"  {gpu_report()}")
        return 0 if torch_info().get("cuda") else 1

    if getattr(args, "tsfm_list", False):
        from .tsfm import ZOO, installed, missing_weights, torch_info

        info = torch_info()
        print(f"  torch: {'آماده · ' + str(info.get('name')) if info.get('ok') else info.get('why')}")
        print("  | مدل | پارامتر | بسته | نصب؟ | وزن‌ها | دستور |")
        print("  | --- | --- | --- | --- | --- | --- |")
        for kid, sp in ZOO.items():
            ok, _why = installed(kid)
            weights = "دارد" if not missing_weights(kid) else "ندارد"
            print(f"  | `{kid}` | {sp['params']} | {sp['pip'] or 'مخزن گیت'} | "
                  f"{'✅' if ok else '✗'} | {weights} | `{sp['install']}` |")
        print("  برای سنجش همهٔ نصب‌شده‌ها در یک جدول:")
        print("    ./scripts/studio.sh --bench --data ~/trade-mcp/logs --predictor tsfm --tsfm all "
              "--tsfm-horizons 3,15")
        return 0

    if getattr(args, "tsfm_selftest", False):
        from .tsfm import BACKENDS, selftest, torch_info

        info = torch_info()
        print(f"  torch: {'آماده' if info.get('ok') else info.get('why')} · دستگاه: "
              f"{info.get('name')} ({info.get('device')})")
        if not info.get("ok"):
            print(f"  نصب: {BACKENDS['chronos']['install']}  (بدون venv هم کار می‌کند)")
            return 1
        kind = getattr(args, "tsfm", None) or "chronos"
        if kind not in BACKENDS:
            print(f"  مدل ناشناخته: {kind} — ./scripts/studio.sh --tsfm-list")
            return 2
        print(f"  بار کردن {BACKENDS[kind]['label']} …", flush=True)
        try:
            st = selftest(kind, getattr(args, "tsfm_model", None), args.horizon)
        except Exception as exc:                        # noqa: BLE001
            print(f"  نشد: {exc}")
            print(f"  نصب لازم: {BACKENDS[kind]['install']}")
            return 1
        print(f"  بارگذاری {st['load_sec']}s · هر پیش‌بینی {st['forecast_sec']}s · "
              f"دستگاه {st['torch'].get('name')}")
        print(f"  نمونه: {st['forecast']}")
        print("  حالا: ./scripts/studio.sh --bench --data ~/trade-mcp/logs --predictor tsfm "
              f"--tsfm {kind}")
        return 0

    if getattr(args, "doctor", False):
        from .llm import LLMAdvisor
        from .llmdiag import best_url, diagnose, format_report, verdict

        advisor = LLMAdvisor(cfg, cfg.state_dir / "llm_calls.json")
        model = args.model or advisor.ollama_model
        url = args.ollama_url or advisor.ollama_url
        print(f"═══ عیب‌یابی مدل: {model} روی {url} ═══")
        probes = diagnose(url, model)
        print(format_report(probes, verdict(probes, model)))
        fixed = best_url(probes)
        if fixed and fixed != url:
            print(f"  برای همین اجرا: ./scripts/studio.sh --serve --ollama-url {fixed}")
        return 0

    print(f"═══ استودیو: {symbol} · گام {args.step_min} دقیقه · افق {args.horizon} کندل ═══")
    if getattr(args, "history_pull", None):
        return cmd_history_pull(cfg, args)
    if getattr(args, "history_inspect", False):
        import datetime as _dt

        from .history import inspect_hcc

        target = Path(args.history_inspect).expanduser()
        if target.is_dir():
            files = sorted(target.glob("*.hcc"))
        else:
            files = [target]
        for f in files:
            if not f.exists():
                print(f"  نیست: {f}")
                continue
            info = inspect_hcc(f)
            lay = info["layout"] or {}
            print(f"  {f.name}: {info['bytes']:,} بایت · بار {info['bars']:,} · "
                  f"رکورد {lay.get('record', '?')} بایتی · آفست زمان {lay.get('time_off', '?')} · "
                  f"گام {lay.get('step_s', '?')} ثانیه")
            for c in info.get("candidates", [])[:3]:
                print(f"    کاندید: رکورد {c['record']} · آفست {c['time_off']} · "
                      f"گام {c['step_s']}s · {c['hits']} ضربه · نسبت {c['ratio']}")
            if info.get("first"):
                a = _dt.datetime.fromtimestamp(info["first"], _dt.timezone.utc)
                b = _dt.datetime.fromtimestamp(info["last"], _dt.timezone.utc)
                print(f"    {a:%Y-%m-%d %H:%M} → {b:%Y-%m-%d %H:%M} · آخرین قیمت {info['close']}")
            print(f"    سربرگ: {info['head'][:96]}")
        return 0
    if getattr(args, "history_where", False):
        return cmd_history_where(cfg, args)
    if getattr(args, "history", None) and getattr(args, "bench", False):
        # بارهای M1 از فایل بروکر؛ نیازی به لاگ تیک نیست
        from .history import load_bars, summary as _hist_summary

        try:
            cands = load_bars(args.history)
        except (FileNotFoundError, ValueError) as exc:
            print(f"  تاریخ‌فایل: {exc}")
            from .history import discover as _disc, inspect_hcc

            for f in [x for x in _disc(args.history) if x.suffix.lower() == ".hcc"][:3]:
                info = inspect_hcc(f)
                lay = info["layout"] or {}
                print(f"  · {f.name}: {info['bytes']:,} بایت · رکورد "
                      f"{lay.get('record', '?')} · آفست {lay.get('time_off', '?')} · "
                      f"گام {lay.get('step_s', '?')}s · بار {info['bars']}")
                print(f"    سربرگ: {info['head'][:72]}")
            return 1
        print(f"  داده: {_hist_summary(cands)} · از {args.history}")
        from .history import LAST_HCC

        if LAST_HCC:
            print(f"  فایل {LAST_HCC['file']}: {LAST_HCC['bytes']:,} بایت · رکورد "
                  f"{LAST_HCC['record']} · آفست {LAST_HCC['time_off']} · گام "
                  f"{LAST_HCC['step_s']}s · از {LAST_HCC['parsed']:,} رکورد "
                  f"{LAST_HCC['kept']:,} بار ماند (فایل جا برای "
                  f"{LAST_HCC['possible']:,} رکورد دارد)")
            if LAST_HCC["kept"] < 0.5 * max(1, LAST_HCC["possible"]):
                print("  ! کمتر از نصف فایل بار شد — چیدمان مشکوک است:")
                for c_ in LAST_HCC.get("candidates", []):
                    print(f"    کاندید: رکورد {c_['record']} · آفست {c_['time_off']} · "
                          f"گام {c_['step_s']}s · {c_['hits']} ضربه")
        if len(cands) < 500:
            print("  کندل کافی نیست (حداقل ۵۰۰ لازم است).")
            return 1
        if getattr(args, "tsfm_only", False):
            print(f"  داده: {len(cands):,} کندل M1 · فقط مدل بنیادی")
            return _bench_tsfm_zoo(cands, args)
        return _bench_tsfm_zoo(cands, args)
    found = find_tick_files(root, symbol)
    # حتی وقتی --data می‌دهی، پوشه‌های logs زیرش را هم بگرد
    logs = [d for d in discover_tick_dirs(symbol, [root]) if str(d) != str(root)]
    if not found and logs:
        # داده در پوشهٔ logs است؛ همان‌جا ریشهٔ داده شود
        root, found = logs[0], find_tick_files(logs[0], symbol)
    print(f"  داده: {root} · {len(found)} فایل ({probe_tick_file(found[0]).get('kind') if found else '?'})")
    if not found:
        from .lab import data_report

        print(data_report(symbol, logs + ([root] if args.data else [])))
        return 1

    if getattr(args, "scan", False):
        from .studio import render_scan

        studio = Studio(root, symbol, out_dir, chat=None, step_min=args.step_min,
                        horizon=args.horizon, flat_bp=args.flat_bp, extra_dirs=logs,
                        cost_bp=args.cost_bp)
        rows = studio.scan()
        if not rows:
            print("  کندل کافی نیست.")
            return 1
        cov = studio.coverage()
        print(f"  داده: {cov['files']} فایل · {cov['ticks']:,} تیک · {cov['candles']} کندل M1 · شکاف {cov['gaps']}")
        print("  " + render_scan(rows, args.cost_bp).replace("\n", "\n  "))
        best = [r for r in rows if r["viable"]]
        if best:
            print(f"  کمترین افق که جای سود دارد: {best[0]['horizon']} کندل "
                  f"(میانگین {best[0]['avg_abs_bp']}bp در برابر هزینهٔ {args.cost_bp}bp)")
        else:
            print(f"  هیچ افقی تا {rows[-1]['horizon']} کندل میانگین حرکتش از ۲ برابر هزینه "
                  f"({args.cost_bp * 2:g}bp) بیشتر نیست؛ با این هزینه معامله معنا ندارد.")
        return 0

    if getattr(args, "bench", False):
        from .ml import score, walk_forward
        from .studio import Studio as _Studio

        probe = _Studio(root, symbol, out_dir, chat=None, step_min=args.step_min,
                        horizon=args.horizon, extra_dirs=logs, skip_frozen=not args.no_skip_frozen)
        if not probe.ensure_data():
            print("  داده کافی نیست.")
            return 1
        cands = probe.candles
        if getattr(args, "tsfm_only", False):
            # فقط مدل‌های بنیادی: نه آموزش راه‌رونده، نه جدول‌های دیگر (برای افق‌های بلند)
            print(f"  داده: {len(cands)} کندل M1 · فقط مدل بنیادی")
            _bench_tsfm_zoo(cands, args)
            return 0
        print(f"  داده: {len(cands)} کندل M1 · آموزش راه‌رونده (هیچ نگاهی به آینده)")
        print("  | افق | نمونه | مدل یادگیرنده | همیشه بالا | خنثی | تساوی | خالص bp |")
        print("  | --- | --- | --- | --- | --- | --- | --- |")
        for h in (1, 2, 3):
            out = walk_forward(cands, h)
            if not out.get("ok"):
                print(f"  | {h} | — | {out.get('error')} | — | — | — |")
                continue
            sc = score(out["preds"], cands, h, args.cost_bp)
            print(f"  | {h} | {sc['n']} | **{sc['hit_pct']}%** ({sc['directional']} تصمیم) | "
                  f"{sc['always_up_pct']}% | {sc['flat_pct']}% | {sc['ties_pct']}% | {sc['net_bp']:+.1f} |")
        print("  «تساوی» = کندل‌هایی که قیمتشان دقیقاً تغییر نکرد؛ برای هر دو جهت باخت شمرده می‌شوند.")
        print("  اگر ستون مدل از «همیشه بالا» جلوتر نبود، مدل یادگیرنده هم روی این داده لبه ندارد.")
        print("")

        # سؤال دوم: نه «کدام طرف»، بلکه «آیا حرکت آن‌قدر بزرگ می‌شود که ۱bp هزینه را بپوشاند؟»
        from .ml import score_move

        print(f"  سؤال دوم: آیا |حرکت| از {args.move_bp:g}bp بیشتر می‌شود؟  (آستانهٔ انتخاب "
              f"p ≥ {args.move_p:g})")
        print("  | افق | نمونه | نرخ پایهٔ حرکت بزرگ | مدل انتخاب کرد | دقت در انتخاب | لیفت | AUC "
              "| میانگین |حرکت| در انتخاب |")
        print("  | --- | --- | --- | --- | --- | --- | --- | --- |")
        gates: list[tuple[int, dict[str, Any]]] = []
        for h in (1, 2, 3):
            mv = walk_forward(cands, h, target="move", move_bp=args.move_bp)
            if not mv.get("ok"):
                print(f"  | {h} | — | {mv.get('error')} | — | — | — | — | — |")
                continue
            gates.append((h, mv))
            sm = score_move(mv["preds"], threshold=args.move_p, move_bp=args.move_bp)
            print(f"  | {h} | {sm['n']} | {sm['base_pct']}% | {sm['selected']} "
                  f"({sm['selected_pct']}%) | {sm['precision_pct']}% | {sm['lift_pct']:+.1f} | "
                  f"{sm['auc']} | {sm['avg_abs_bp_sel']}bp در برابر {sm['avg_abs_bp_all']}bp |")
        print("  AUC نزدیک ۰.۵ = مدل بزرگی هم چیزی نمی‌بیند؛ بالای ۰.۶ = سیگنال واقعی.")
        print("")

        # دانستن «کِی» فقط وقتی ارزش دارد که با یک جهت‌دهنده به سود تبدیل شود
        from .ml import STRATEGIES, gate_eval

        print(f"  آیا «کِی» به پول تبدیل می‌شود؟  (هزینهٔ {args.cost_bp:g}bp در هر معامله، "
              f"گیت p ≥ {args.move_p:g})")
        print("  | افق | روش | داخل گیت: n / دقت / خالص هر معامله | همهٔ دقیقه‌ها: n / دقت / خالص هر معامله |")
        print("  | --- | --- | --- | --- |")
        for h, mv in gates:
            ge = gate_eval(cands, mv["preds"], h, threshold=args.move_p, cost_bp=args.cost_bp)
            for name in STRATEGIES:
                g = ge["rows"][f"{name}_gate"]
                a = ge["rows"][f"{name}_all"]
                print(f"  | {h} | {STRATEGIES[name]} | {g['n']} / {g['hit_pct']}% / "
                      f"{g['per_trade_bp']:+.2f}±{g['se_bp']:.2f}bp | {a['n']} / {a['hit_pct']}% / "
                      f"{a['per_trade_bp']:+.2f}±{a['se_bp']:.2f}bp |")
        print("  «خالص هر معامله» منهای هزینهٔ ۱bp است؛ ± خطای معیار است. |t| زیر ۲ یعنی همان "
              "مثبت هم می‌تواند شانس باشد.")
        print("")

        # آیا آن سلولِ مثبت با آستانهٔ سخت‌گیرانه‌تر/آسان‌تر هم می‌ماند؟
        print(f"  پایداری: قاعدهٔ ۵ دقیقه داخل گیت، افق {args.horizon}، با آستانه‌های مختلف")
        print("  | آستانهٔ p | تعداد | دقت | خالص هر معامله | t | حکم |")
        print("  | --- | --- | --- | --- | --- | --- |")
        for thr in (0.50, 0.55, 0.60, 0.65, 0.70):
            ge = None
            for h, mv in gates:
                if h == args.horizon:
                    ge = gate_eval(cands, mv["preds"], h, threshold=thr, cost_bp=args.cost_bp)
            if ge is None:
                ge = gate_eval(cands, gates[0][1]["preds"], gates[0][0], threshold=thr,
                               cost_bp=args.cost_bp)
            row = ge["rows"]["momentum5_gate"]
            verdict = ("قابل اتکا" if row["t"] >= 2 else
                       "نویز" if row["n"] < 30 else "ضعیف")
            print(f"  | {thr:.2f} | {row['n']} | {row['hit_pct']}% | "
                  f"{row['per_trade_bp']:+.2f}±{row['se_bp']:.2f}bp | {row['t']:+.2f} | {verdict} |")
        print("")

        # دیوار ریاضی: با این اندازهٔ حرکت، دقت لازم برای سربه‌سر شدن چقدر است؟
        from .ml import breakeven_table

        print(f"  دیوار ریاضی با هزینهٔ {args.cost_bp:g}bp در هر معامله:")
        print("  | افق | میانگین |حرکت| | دقت لازم برای سربه‌سر | قاعدهٔ ۵ دقیقه | فاصله |")
        print("  | --- | --- | --- | --- | --- |")
        try:
            want_h = tuple(int(x) for x in str(getattr(args, "tsfm_horizons", "")).split(",")
                           if x.strip())
        except ValueError:
            want_h = ()
        for row in breakeven_table(cands, tuple(sorted({1, 2, 3, 5, 10, 15, *want_h})),
                                   cost_bp=args.cost_bp):
            mark = " ✅" if row["gap_pct"] <= 0 else ""
            print(f"  | {row['horizon']} | {row['avg_abs_bp']}bp | **{row['breakeven_pct']}%** | "
                  f"{row['momentum_pct']}% | {row['gap_pct']:+.1f} واحد{mark} |")
        print("  این عدد به مدل کاری ندارد: خاصیت بازار و هزینهٔ توست. اگر به آن نرسی، مدل بهتر هم "
              "نجاتت نمی‌دهد؛ راه‌های واقعی: افق بزرگ‌تر یا هزینهٔ کمتر.")
        print(f"  اگر لیفت مثبت بود: ./scripts/studio.sh --serve --predictor ml --target move "
              f"--move-bp {args.move_bp:g} --move-p {args.move_p:g}")
        print("")

        _bench_tsfm_zoo(cands, args)
        return 0

    models = [m.strip() for m in (getattr(args, "models", None) or "").split(",") if m.strip()]
    if models:
        from .llm import LLMAdvisor
        from .studio import render_scoreboard

        cfg.set("llm.provider", "ollama")
        report_dir.mkdir(parents=True, exist_ok=True)
        rows: list[dict[str, Any]] = []
        for name in models:
            cfg.set("llm.ollama_model", name)
            advisor = LLMAdvisor(cfg, cfg.state_dir / "llm_calls.json")
            ok, why = advisor.preflight()
            print(f"  ─ {name}: " + ("آماده" if ok else f"جواب نداد ({why[:60]})"), flush=True)
            tag = name.replace(":", "-").replace("/", "-")
            one = Studio(root, symbol, cfg.state_dir / "bench" / tag,
                         chat=(lambda msgs, np=None, a=advisor: a.chat(msgs, np)) if ok else None,
                         step_min=args.step_min, horizon=args.horizon, flat_bp=args.flat_bp,
                         min_conf=args.min_conf, extra_dirs=logs,
                         skip_frozen=not args.no_skip_frozen, use_cache=not args.fresh)
            one.model_tag = name
            made = one.walk(limit=args.limit)
            rv = one.review()
            print(f"    تصمیم: {rv['totals']['decisions']} · جهتی: {rv['significance']['n']} · "
                  f"دقت جهت‌دار: {rv['significance']['hit_pct']}% · "
                  f"خالص: {rv['trades']['net_bp']:+.1f}bp", flush=True)
            rows.append({
                "model": name, "ok": ok, "why": why, "review": one.review(),
                "seconds_per_call": round(one.llm_seconds / one.llm_calls, 1) if one.llm_calls else None,
            })
        table = render_scoreboard(rows)
        (report_dir / "scoreboard.md").write_text(
            f"# مقایسهٔ مدل‌ها — {symbol}\n\n{time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())}\n\n"
            f"- داده: {len(logs) and logs[0] or root} · افق {args.horizon} کندل · گام {args.step_min} دقیقه "
            f"· حداکثر {args.limit or 'همه'} تصمیم\n\n{table}\n", encoding="utf-8")
        print("  " + table.replace("\n", "\n  "))
        print(f"  فایل: {report_dir / 'scoreboard.md'}  ·  برای پوش: ./scripts/review-push.sh")
        return 0

    predictor = getattr(args, "predictor", "llm")
    ml_table: dict[int, Any] | None = None
    if predictor in ("ml", "hybrid"):
        from .ml import predict_map

        probe = Studio(root, symbol, out_dir, chat=None, step_min=args.step_min,
                       horizon=args.horizon, extra_dirs=logs, skip_frozen=not args.no_skip_frozen)
        if not probe.ensure_data():
            print("  داده کافی نیست.")
            return 1
        print(f"  مدل یادگیرنده روی {len(probe.candles)} کندل آموزش می‌بیند…", flush=True)
        target = getattr(args, "target", "dir")
        question = ""
        if target == "move":
            print(f"  سؤال: آیا حرکت {args.horizon} کندل بعد از {args.move_bp:g}bp بزرگ‌تر می‌شود؟ "
                  f"(مدل بزرگی) و به کدام سمت؟ (مدل جهت)", flush=True)
            question = (f"آیا |حرکت| {args.horizon} کندل بعد از {args.move_bp:g}bp بیشتر می‌شود؟ "
                        f"(آستانهٔ p ≥ {args.move_p:g})")
        ml_table = predict_map(probe.candles, args.horizon, target=target,
                               move_bp=args.move_bp, move_p_min=args.move_p)
        if not ml_table:
            print("  نمونهٔ کافی برای آموزش نبود (دست‌کم ~۳۵۰ کندل لازم است).")
            return 1
        if predictor == "ml":
            if target == "move":
                print(f"  {len(ml_table)} کندل از {len(probe.candles)} کندل برای معامله انتخاب شد "
                      f"(بقیه خنثی‌اند تا هزینه پرداخت نشود) · منبع تصمیم‌ها: ml")
                if ml_table:
                    print(f"  مدل: {args.target} · آستانهٔ حرکت {args.move_bp:g}bp · "
                          f"حداقل احتمال {args.move_p:g}")
            else:
                print(f"  پیش‌بینی برای {len(ml_table)} کندل آماده شد · منبع تصمیم‌ها: ml")
        else:
            print(f"  مشاور یادگیرنده برای {len(ml_table)} کندل آماده شد؛ ایجنت زبانی تصمیم نهایی را "
                  "می‌گیرد (منبع: ollama).")

    tsfm_kind = ""
    if predictor == "tsfm":
        from .tsfm import ZOO, build_forecaster, installed, spec, torch_info, tsfm_table

        tsfm_kind = getattr(args, "tsfm", None) or "chronos"
        if tsfm_kind == "all":                       # در اپ یک مدل لازم است، نه جدول
            ready = [k for k in ZOO if installed(k)[0]]
            if not ready:
                print("  هیچ مدلی نصب نیست: ./scripts/install-tsfm.sh chronos")
                return 1
            tsfm_kind = ready[0]
            print(f"  «all» فقط برای سنجش است؛ در اپ {ZOO[tsfm_kind]['label']} بالا می‌آید.")
        if tsfm_kind not in ZOO:
            print(f"  مدل ناشناخته: {tsfm_kind} — ./scripts/studio.sh --tsfm-list")
            return 2
        sp_serve = spec(tsfm_kind)
        info = torch_info()
        if not info.get("ok"):
            print(f"  مدل بنیادی آماده نیست: {info.get('why')}")
            print(f"  نصب: {sp_serve['install']}")
            print("  یا با --predictor ml روی مدل یادگیرندهٔ خودی بمان.")
            return 1
        if not info.get("cuda") and str(getattr(args, "tsfm_device", "") or "").lower() != "cpu":
            print(f"  {gpu_report()}")
            return 2
        print(f"  دستگاه: {info.get('name')} ({info.get('device')}) · torch {info.get('torch')}")
        probe = Studio(root, symbol, out_dir, chat=None, step_min=args.step_min,
                       horizon=args.horizon, extra_dirs=logs, skip_frozen=not args.no_skip_frozen)
        if not probe.ensure_data():
            print("  داده کافی نیست.")
            return 1
        ctx = getattr(args, "tsfm_ctx", None) or sp_serve["context"]
        label = sp_serve["label"]
        print(f"  بار کردن {label} …", flush=True)
        try:
            forecaster = build_forecaster(tsfm_kind, getattr(args, "tsfm_model", None),
                                          getattr(args, "tsfm_device", None))
        except Exception as exc:                        # noqa: BLE001
            print(f"  مدل بار نشد: {exc}")
            print(f"  نصب: {sp_serve['install']}")
            return 1
        total_preview = max(1, (len(probe.candles) - ctx - args.horizon) // max(1, args.tsfm_stride))
        started = time.time()

        def _progress(done: int, total: int) -> None:
            if total and (done % max(1, total // 10) < 16 or done >= total):
                rate = done / max(1e-9, time.time() - started)
                left = (total - done) / rate if rate else 0
                print(f"  پیشرفت: {done}/{total} · {rate:.1f} پنجره در ثانیه · "
                      f"~{left / 60:.1f} دقیقه مانده", flush=True)

        try:
            ml_table = tsfm_table(probe.candles, args.horizon, forecaster, ctx=ctx,
                                  stride=max(1, args.tsfm_stride), min_conf=args.min_conf,
                                  margin=getattr(args, "tsfm_margin", 0.55),
                                  source=tsfm_kind, progress=_progress)
        except RuntimeError as exc:
            print(f"  {exc}")
            return 1
        if not ml_table:
            print(f"  پنجرهٔ کافی نبود: {len(probe.candles)} کندل داری و {ctx + args.horizon} لازم است.")
            return 1
        print(f"  {len(ml_table)} پیش‌بینی از {label} در {time.time() - started:.0f} ثانیه · "
              f"منبع تصمیم‌ها: {tsfm_kind}")

    chat = None
    if not args.no_llm and predictor not in ("ml", "tsfm"):
        # استودیو روی دادهٔ آفلاین با مدل محلی تصمیم می‌گیرد؛ مسیر gemini مال چرخهٔ زنده است
        cfg.set("llm.provider", "ollama")
        if args.model:
            cfg.set("llm.ollama_model", args.model)
        if args.ollama_url:
            cfg.set("llm.ollama_url", args.ollama_url)
        if args.num_ctx:
            cfg.set("llm.ollama_num_ctx", args.num_ctx)
        if getattr(args, "timeout", None):
            cfg.set("llm.timeout_s", args.timeout)
            cfg.set("llm.timeout_strict", True)
        if getattr(args, "max_calls_per_hour", None) is not None:
            cfg.set("llm.max_calls_per_hour", args.max_calls_per_hour)
            cfg.set("llm.quota_strict", True)     # فقط وقتی خودش خواسته سقف اعمال می‌شود
        advisor = LLMAdvisor(cfg, cfg.state_dir / "llm_calls.json")
        ok, why = advisor.preflight()
        if not ok and not args.ollama_url:
            from .llmdiag import candidate_urls

            for alt in candidate_urls(advisor.ollama_url)[1:]:
                cfg.set("llm.ollama_url", alt)
                try_advisor = LLMAdvisor(cfg, cfg.state_dir / "llm_calls.json")
                ok_alt, why_alt = try_advisor.preflight()
                if ok_alt:
                    advisor, ok, why = try_advisor, True, why_alt
                    print(f"  مدل روی {alt} جواب داد؛ همان استفاده می‌شود.")
                    break
        if ok:
            note = getattr(advisor, "quota_note", "")
            studio_tag = args.model or advisor.ollama_model
            print(f"  مدل: آماده است · {advisor.ollama_model} · سقف فراخوانی: {advisor.quota_label()}"
                  + (f" {note}" if note else "")
                  + f" · مهلت هر پاسخ {advisor.timeout:g} ثانیه · حداکثر {advisor.num_predict} توکن"
                  + (f" {advisor.timeout_note}" if getattr(advisor, "timeout_note", "") else ""))

            def chat(messages, num_predict=None):  # noqa: ANN001, ANN202
                return advisor.chat(messages, num_predict)
        else:
            print(f"  مدل جواب نداد: {why[:120]}")
            print("  ─ با قاعدهٔ تکانه جلو می‌رود و در جدول، منبع هر تصمیم «rule» نوشته می‌شود.")
            print("  ─ برای فهمیدن علت: ./scripts/studio.sh --doctor")
            print("  ─ یا مدل کوچک‌تر: ./scripts/studio.sh --serve --model qwen2.5:1.5b-instruct")

    studio = Studio(root, symbol, out_dir, chat=chat, step_min=args.step_min,
                    horizon=args.horizon, flat_bp=args.flat_bp, min_conf=args.min_conf,
                    extra_dirs=logs, skip_frozen=not args.no_skip_frozen,
                    report_dir=report_dir, use_cache=not args.fresh)
    if predictor == "ml" and getattr(args, "target", "dir") == "move" and ml_table is not None:
        studio.question_label = question
    if chat is not None and getattr(args, "model", None):
        studio.model_tag = args.model
    if ml_table is not None and predictor == "hybrid":
        studio.ml_hint = {i: {"p_up": v.get("p_up"), "direction": v["direction"]}
                          for i, v in ml_table.items()}

    if ml_table is not None and predictor == "tsfm":
        def _tsfm(i: int) -> dict[str, Any]:
            hit = ml_table.get(i)
            if hit is None:
                return {"direction": "flat", "strength": 0.0, "confidence": 0.0,
                        "reason": "بیرون از پنجرهٔ مدل", "horizon": args.horizon}
            return dict(hit)
        studio.rule = _tsfm
        studio.rule_source = tsfm_kind
        studio.model_tag = tsfm_kind
        studio.start_index = min(ml_table)
        studio.question_label = f"پیش‌بینی {tsfm_kind} برای {args.horizon} کندل بعد (zero-shot)"

    if ml_table is not None and predictor == "ml":
        def _ml(i: int) -> dict[str, Any]:
            hit = ml_table.get(i)
            if hit is None:
                return {"direction": "flat", "strength": 0.0, "confidence": 0.0,
                        "reason": f"کندل {i}: بیرون از بازهٔ آموزش مدل", "horizon": args.horizon}
            return dict(hit)

        studio.rule = _ml
        studio.model_tag = "ml"
        studio.rule_source = "ml"
        studio.start_index = min(ml_table)      # از همان‌جا که مدل چیزی برای گفتن دارد

    if args.rule == "trend" and chat is None:
        from .studio import trend_rule

        studio.rule = lambda i: trend_rule(studio.candles, i, studio.flat_bp)

    def progress(info: dict[str, Any]) -> None:
        eta = info.get("eta_s") or 0
        print(f"  پیشرفت: {info['made']}/{info['total']} · دقت تا اینجا {info['hit_pct']}% · "
              f"خالص {info['net_bp']:+.0f}bp · ~{eta // 60} دقیقه مانده", flush=True)

    if args.serve:
        # اول اپ بالا بیاید، بعد گرم‌کردن؛ وگرنه یک فراخوانی کندِ مدل، صفحه را قفل می‌کند
        warm = max(0, int(args.warm))
        ready = threading.Event()

        def _ready(port: int) -> None:
            ready.set()

        threading.Thread(target=serve, args=(out_dir, symbol, args.port),
                         kwargs={"studio": studio, "on_ready": _ready}, daemon=True).start()
        ready.wait(5)
        url = f"http://127.0.0.1:{args.port}"
        print("  " + "─" * 40)
        print(f"  اپ آماده است: {url}")
        print("  دکمه‌های «قدم بعد / ۵ قدم / تا آخر» ایجنت را جلو می‌برند.")
        print(f"  گزارش بازبینی: {url}/review.md  (دکمهٔ 📄 بالای چارت)")
        print(f"  گزارش: {report_dir / 'review.md'}  ·  برای پوش: ./scripts/review-push.sh")
        cached = len(studio.cache)
        if cached:
            print(f"  کش مدل: {cached} پاسخ ذخیره‌شده (با --fresh نادیده گرفته می‌شود)")
        print("  " + "─" * 40)
        if not args.no_open:
            try:
                import webbrowser

                webbrowser.open(url)
            except Exception:  # noqa: BLE001
                pass
        if warm:
            def _warm_up() -> None:
                with studio.lock:
                    if chat is not None:
                        print(f"  مدل در حال آماده‌سازی روی {warm} کندل اول است "
                              "(اولین پاسخ ممکن است ۳۰–۹۰ ثانیه طول بکشد)…", flush=True)
                    studio.walk(limit=warm)
                    print(f"  آماده‌سازی تمام شد: {len(studio.preds)} تصمیم.", flush=True)

            threading.Thread(target=_warm_up, daemon=True).start()

        if not args.auto:
            print("  تا وقتی این پنجره باز است اپ کار می‌کند (Ctrl+C برای بستن).")
            try:
                while True:
                    time.sleep(3600)
            except KeyboardInterrupt:
                print("\n  بسته شد.")
                if (report_dir / "review.md").exists():
                    print(f"  برای پوش گزارش: ./scripts/review-push.sh")
                return 0

    result = studio.walk(limit=args.limit, progress=progress)
    if not result.get("ok"):
        print("  " + str(result.get("error")))
        return 1
    print(f"  کندل: {result['candles']} · تصمیم: {result['predictions']} · سنجیده: {result['scored']}")
    print(f"  دقت جهت: {result['hit_pct']}% · معامله: {result['bets']} · خالص: {result['net_bp']:+.1f}bp "
          f"· میانگین: {result['avg_bp']:+.2f}bp")
    trades = studio.trade_stats()
    print(f"  معاملات کاغذی: {trades['closed']} بسته · {trades['open']} باز · برد {trades['win_pct']}% · "
          f"خالص {trades['net_bp']:+.1f}bp · هزینهٔ پرداختی {trades['cost_paid_bp']:.0f}bp")
    if result.get("failures"):
        print(f"  خطای مدل: {result['failures']} (آخرین: {result['last_error']})")
    print(f"  گزارش بازبینی (همین را بفرست): {report_dir / 'review.md'}")
    print(f"  نسخهٔ CSV/JSON: {out_dir / 'review.csv'} · {out_dir / 'review.json'}")
    print(f"  وضعیت: {out_dir / 'state.json'}")
    print(f"  پیش‌بینی‌ها: {out_dir / 'predictions.jsonl'}")
    return 0


def cmd_replay(cfg: Config, args: argparse.Namespace) -> int:
    import random

    from .loop import resolve_harvester_dir
    from .replay import Replay, load_cache, model_predict, save_cache

    root = resolve_harvester_dir(cfg.path("data.harvester_dir", "~/mt5/MQL5/Files/harvester"))
    symbol = args.symbol or (cfg.symbols or ["XAUUSD_i"])[0]
    out_dir = cfg.path(args.out, args.out)
    if args.model:
        cfg.set("llm.ollama_model", args.model)

    if args.fake:
        def predictor(bars, horizon):  # noqa: ANN001, ANN202
            if args.fake == "momentum":
                ref = bars[-min(len(bars), 300)]
                direction = "up" if bars[-1].close > ref.close else "down" if bars[-1].close < ref.close else "flat"
                analysis = f"قاعده: مقایسهٔ قیمت با ۵ دقیقهٔ قبل ({direction})"
            else:
                direction = args.fake if args.fake != "random" else random.choice(["up", "down", "flat"])
                analysis = f"پیش‌بینی ساختگی: {direction}"
            return {"direction": direction, "phase": "steady", "strength": 0.5,
                    "confidence": 0.5, "horizon_s": horizon, "expected_bp": 0.0,
                    "analysis": analysis}
    else:
        advisor = LLMAdvisor(cfg, cfg.state_dir / "llm_calls.json")
        ok, why = False, ""
        for attempt in range(1, 6):  # مدل ممکن است همین حالا در حال بارگذاری باشد
            ok, why = advisor.preflight()
            if ok:
                break
            print(f"  تلاش {attempt}/5: {why}")
            time.sleep(6)
        if not ok:
            print("  مدل جواب نمی‌دهد. این دو خط را بزن و خروجی‌شان را بفرست:")
            print("    curl -sS -o /tmp/oll.json -w '%{http_code}\n' -X POST "
                  f"{advisor.ollama_url}/api/chat -d '{{\"model\":\"{advisor.ollama_model}\","
                  "\"messages\":[{\"role\":\"user\",\"content\":\"سلام\"}],\"stream\":false}'; cat /tmp/oll.json")
            print("    journalctl --user -u ollama -n 25 --no-pager")
            return 1
        print(f"  مدل آماده است: {why}")

        cache = load_cache(out_dir / "llm_cache.json")

        def predictor(bars, horizon):  # noqa: ANN001, ANN202
            return model_predict(advisor.chat, bars, horizon, cache)

    run = Replay(
        root=root,
        symbol=symbol,
        predictor=predictor,
        step_s=args.step,
        horizon_s=args.horizon,
        warmup_s=args.warmup,
        cost_bp=args.cost_bp,
        out_dir=cfg.path(args.out, args.out),
    )
    stats = run.run(limit_steps=args.limit)
    if not stats.get("ok"):
        print("  " + str(stats.get("error")))
        return 1
    if stats.get("failures"):
        print(f"  پیش‌بینی‌های ناموفق: {stats['failures']} · آخرین خطا: {stats.get('last_error')}")
    if not stats.get("steps") and stats.get("failures"):
        print("  هیچ پیش‌بینی‌ای ساخته نشد؛ اول مدل را بالا بیاور (ollama serve) بعد دوباره.")
        return 1
    print(f"  پیش‌بینی: {stats['steps']} · سنجیده: {stats['scored']} · درست: {stats['hit_pct']}% "
          f"· میانگین خالص: {stats['avg_net_bp']}bp · {stats['elapsed_s']}s")
    for direction, bucket in sorted((stats.get("by_direction") or {}).items()):
        print(f"    {direction}: n={bucket['n']} · درست {bucket['hit_pct']}% · میانگین {bucket['avg_bp']}bp")
    if not args.fake:
        save_cache(out_dir / "llm_cache.json", cache)
    print(f"  گزارش: {out_dir / 'index.html'}")
    if args.publish and not args.fake:
        pub = Publisher(cfg, cfg.root).publish(
            {
                "backtest/index.html": (out_dir / "index.html").read_text(encoding="utf-8"),
                "backtest/predictions.jsonl": (out_dir / "predictions.jsonl").read_text(encoding="utf-8"),
                "backtest/stats.json": (out_dir / "stats.json").read_text(encoding="utf-8"),
            },
            "replay: پیش‌بینی ۵ دقیقه‌ای مدل روی تیک‌های واقعی",
        )
        print(f"  پوش: {pub.get('status') or pub.get('error') or pub}")
    return 0


def cmd_demo(cfg: Config, args: argparse.Namespace) -> int:
    demo_root = cfg.root / "var" / "demo" / utc_stamp()
    ensure_dir(demo_root)
    cfg.set("data.source", "synthetic")
    cfg.set("data.state_dir", str(demo_root))
    cfg.set("paper.sqlite", str(demo_root / "paper.sqlite3"))
    cfg.set("publish.enabled", False)
    cfg.set("llm.enabled", False)
    cfg.set("data.symbols", ["BTCUSD", "ETHUSD", "SOLUSD", "EURUSD"])
    cfg.set("paper.starting_balance", 10000.0)

    from .loop import Runner

    runner = Runner(cfg)
    now = int(time.time()) - args.step * args.cycles
    for i in range(args.cycles):
        result = runner.run_cycle(now_ts=now + i * args.step, publish=False)
        compact = result["compact"]
        print(
            f"چرخه {compact['cycle']:>2} | {compact['ts']} | equity={compact['equity']:,.2f} "
            f"({compact['pnl_pct']:+.3f}%) | افت={compact['drawdown_pct']:.2f}% | "
            f"بسته={compact['trades_closed_cycle']} | {compact['variant']}@L{compact['level']}"
        )
    report = demo_root / "reports" / "latest.md"
    print(
        "\n⚠️  این دمو با دادهٔ ساختگی اجرا شد؛ سود/زیان‌اش واقعی نیست و فقط "
        "سلامت مسیر داده→استراتژی→گزارش را نشان می‌دهد."
    )
    print(f"گزارش نمونه: {report}")
    print(f"ژورنال: {demo_root / 'paper.sqlite3'}")
    if not args.keep:
        print("(برای نگه‌داشتن این نمونه همان‌جا بماند؛ پوشه در var/demo است)")
    return 0


def cmd_status(cfg: Config, args: argparse.Namespace) -> int:
    store = Store(cfg.path("paper.sqlite", "var/paper.sqlite3"))
    policy = store.get_meta("policy") or {}
    payload = {
        "ts": utc_iso(),
        "balance": store.get_meta("balance"),
        "peak_equity": store.get_meta("peak_equity"),
        "streak_losses": store.get_meta("streak_losses", 0),
        "streak_wins": store.get_meta("streak_wins", 0),
        "overall": store.stats(),
        "per_symbol": store.per_symbol_stats(),
        "open_positions": [p.as_dict() for p in store.load_positions().values()],
        "policy": describe(policy) if policy else "—",
        "recent_trades": store.recent_trades(10),
    }
    store.close()
    print(json.dumps(payload, ensure_ascii=False, indent=2, default=str))
    return 0


def cmd_report(cfg: Config, args: argparse.Namespace) -> int:
    path = cfg.state_dir / "reports" / "latest.md"
    if not path.exists():
        candidates = sorted(
            (p for p in cfg.root.glob("var/**/reports/latest.md") if p.is_file()),
            key=lambda p: p.stat().st_mtime,
            reverse=True,
        )
        if candidates:
            path = candidates[0]
    if not path.exists():
        print("هنوز گزارشی ساخته نشده. اول `tradeagent demo` یا `tradeagent cycle` را اجرا کن.")
        return 1
    if args.cat:
        print(path.read_text(encoding="utf-8"))
    else:
        print(str(path))
    return 0


def cmd_publish_test(cfg: Config, args: argparse.Namespace) -> int:
    publisher = Publisher(cfg, cfg.root)
    ok, why = publisher.ensure()
    print(f"کلون گزارش: {'OK' if ok else 'ناموفق'} — {why}")
    if not ok:
        return 1
    print(f"مسیر: {publisher.dir}")
    print(f"branch: {publisher.branch}")
    if args.write:
        readme = publisher.dir / str(cfg.get("report.dir", "reports/paper")) / "README.md"
        readme.parent.mkdir(parents=True, exist_ok=True)
        if not readme.exists():
            readme.write_text("# گزارش‌های کاغذی TradeAgent\n\nاین پوشه خودکار نوشته می‌شود.\n", encoding="utf-8")
        from .report import render_readme

        target = publisher.dir / str(cfg.get("report.dir", "reports/paper")) / "README.md"
        target.write_text(render_readme(str(cfg.get("report.dir"))), encoding="utf-8")
        result = publisher.publish(
            {
                str(cfg.get("report.dir", "reports/paper")).strip("/") + "/README.md": target.read_text(
                    encoding="utf-8"
                )
            },
            f"tradeagent: publish smoke test {utc_iso()}",
        )
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0 if result.get("ok") else 1
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    cfg = load_config(args)
    setup_logging(str(cfg.get("general.log_level", "INFO")), cfg.state_dir / "logs" / "tradeagent.log")
    handlers = {
        "init": cmd_init,
        "doctor": cmd_doctor,
        "cycle": cmd_cycle,
        "loop": cmd_loop,
        "demo": cmd_demo,
        "status": cmd_status,
        "report": cmd_report,
        "publish-test": cmd_publish_test,
        "ticks": cmd_ticks,
        "replay": cmd_replay,
        "lab": cmd_lab,
        "studio": cmd_studio,
    }
    handler = handlers.get(args.cmd)
    if handler is None:  # pragma: no cover
        parser.error(f"دستور ناشناخته: {args.cmd}")
        return 2
    try:
        return handler(cfg, args)
    except KeyboardInterrupt:                 # Ctrl+C وسط کار مدل: خروج تمیز، بدون traceback
        print("\n  بسته شد.")
        return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
