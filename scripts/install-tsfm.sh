#!/usr/bin/env bash
# نصب مدل بنیادی (pretrained) برای استودیو — یک‌بار، بعد از آن همه‌چیز آفلاین کار می‌کند.
#
#   ./scripts/install-tsfm.sh            # Chronos-Bolt (آمازون، ۴۸M) — سبک‌ترین راه
#   ./scripts/install-tsfm.sh kronos     # Kronos (مخصوص کندل، ۲۴.۷M) + مخزنش
#   ./scripts/install-tsfm.sh both
#
# نکتهٔ مهم: بسته باید در همان مفسری نصب شود که اپ با آن اجرا می‌شود. دبیان/اوبونتو نصب
# سراسری را با «externally-managed-environment» رد می‌کند، پس این اسکریپت به ترتیب:
#   ۱) اگر .venv هست، همان را استفاده می‌کند؛
#   ۲) وگرنه .venv با --system-site-packages می‌سازد (بسته‌های فعلی را هم می‌بیند)؛
#   ۳) و اگر venv نصب نبود، --user --break-system-packages.
set -euo pipefail
cd "$(dirname "$0")/.."

WHAT="${1:-chronos}"
PY=""
PIP_EXTRA=()

if [ -n "${TRADEAGENT_PY:-}" ] && [ -x "${TRADEAGENT_PY}" ]; then
  PY="$TRADEAGENT_PY"
elif [ -x ".venv/bin/python" ]; then
  PY=".venv/bin/python"
elif python3 -m venv --system-site-packages .venv >/dev/null 2>&1 && [ -x ".venv/bin/python" ]; then
  echo "── .venv ساخته شد (با دسترسی به بسته‌های سیستم) ──────────────────"
  PY=".venv/bin/python"
else
  PY="python3"
  PIP_EXTRA=(--user --break-system-packages)
  echo "── venv در دسترس نیست؛ نصب برای کاربر جاری ───────────────────────"
fi

echo "── مفسر: $PY ───────────────────────────────────────────────────"
"$PY" -c 'import sys; print("   ", sys.executable, sys.version.split()[0])'

pip_install() {                       # pip_install <args…>
  if [ "${DRY_RUN:-0}" = "1" ]; then
    echo "   [dry-run] $PY -m pip install ${PIP_EXTRA[*]:-} $*"
  elif [ "${#PIP_EXTRA[@]}" -gt 0 ]; then
    "$PY" -m pip install "${PIP_EXTRA[@]}" "$@"
  else
    "$PY" -m pip install "$@"
  fi
}

echo "── تست نصب torch با CUDA ────────────────────────────────────────"
if ! "$PY" -c "import torch" 2>/dev/null; then
  pip_install --upgrade pip >/dev/null 2>&1 || true
  # اول چرخ CUDA رسمی، و اگر جواب نداد همان PyPI (روی لینوکس خودش CUDA دارد)
  pip_install torch --index-url https://download.pytorch.org/whl/cu124 \
    || pip_install torch
fi
"$PY" - <<'PYEOF'
import torch
print(f"   torch {torch.__version__} · cuda در دسترس: {torch.cuda.is_available()}")
if torch.cuda.is_available():
    print(f"   کارت: {torch.cuda.get_device_name(0)}")
else:
    print("   ⚠ روی CPU هستیم؛ برای GPU درایور NVIDIA را چک کن (nvidia-smi).")
PYEOF

# venv با --system-site-packages ساخته می‌شود؛ اگر بسته‌ای numpy ۲ یا scipy تازه بیاورد،
# chronos/transformers با «np.long» می‌ترکد. پس بعد از هر نصب، پشته را سر جایش برمی‌گردانیم.
pin_stack() {
  echo "── پین کردن پشتهٔ مشترک (تا نصب یک مدل، مدل قبلی را نشکند) ──────"
  pip_install "numpy>=1.26.4,<2" "scipy>=1.11,<1.14" "pandas<3" \
    "transformers<6,>=4.41" "huggingface_hub>=0.28" || true
  # اگر jax نصب شده باشد، ml-dtypes تازه هم numpy ۲ می‌خواهد
  if "$PY" -c "import jax" 2>/dev/null; then
    pip_install "ml-dtypes<0.6" "numpy>=1.26.4,<2" || true
  fi
}

verify_stack() {
  echo "── آزمون سالم بودن همهٔ خانواده‌ها ──────────────────────────────"
  "$PY" - <<'PYEOF'
import importlib
mods = [("chronos (chronos/chronos-base/chronos2)", "chronos"),
        ("timesfm", "timesfm"),
        ("moirai (uni2ts)", "uni2ts.model.moirai"),
        ("moment (momentfm)", "momentfm")]
bad = []
for label, mod in mods:
    try:
        importlib.import_module(mod)
        print(f"   ✅ {label}")
    except Exception as exc:                       # noqa: BLE001
        bad.append(f"{label}: {type(exc).__name__}: {exc}")
        print(f"   ✗ {label} → {exc}")
if bad:
    print("   ⚠ یکی از مدل‌ها شکست؛ ./scripts/install-tsfm.sh repair را بزن.")
    raise SystemExit(1)
PYEOF
}

pin_stack

# کدام بسته و کدام وزن‌ها؟ هر مدل جدا نصب و جدا سنجیده می‌شود.
PIP_PKG=""
WEIGHTS=""
CLONE_KRONOS=0
case "$WHAT" in
  chronos)      PIP_PKG="chronos-forecasting>=1.5"; WEIGHTS="amazon/chronos-bolt-small" ;;
  chronos-base) PIP_PKG="chronos-forecasting>=1.5"; WEIGHTS="amazon/chronos-bolt-base" ;;
  chronos2)     PIP_PKG="chronos-forecasting>=1.5"; WEIGHTS="amazon/chronos-2" ;;
  timesfm)      PIP_PKG="timesfm[torch]";            WEIGHTS="google/timesfm-2.5-200m-pytorch" ;;
  # این دو بسته نسخه‌های قدیمی numpy/transformers را زورکی پایین می‌آورند و مدل‌های
  # قبلی را می‌شکنند؛ پس بدون وابستگی نصب می‌شوند و وابستگی مشترک پایین‌تر پین می‌شود.
  moirai)       PIP_PKG="--no-deps uni2ts"
                # jaxtyping خودش jax می‌خواهد. jax تازه numpy ۲ می‌کشد و chronos را
                # می‌شکند، پس jax 0.4.30 را **همراه با** قید numpy/ml-dtypes می‌گذاریم؛
                # وگرنه pip برای jax باز هم numpy ۲ می‌آورد.
                PIP_EXTRA_PKGS="gluonts lightning jaxtyping einops hydra-core jax>=0.4.26,<0.4.31 numpy>=1.26.4,<2 ml-dtypes<0.6"
                WEIGHTS="Salesforce/moirai-1.0-R-small" ;;
  moment)       PIP_PKG="--no-deps momentfm";         WEIGHTS="AutonLab/MOMENT-1-large" ;;
  kronos)       CLONE_KRONOS=1; WEIGHTS="NeoQuasar/Kronos-small NeoQuasar/Kronos-Tokenizer-base" ;;
  both)         PIP_PKG="chronos-forecasting>=1.5"; WEIGHTS="amazon/chronos-bolt-small"
                CLONE_KRONOS=1 ;;
  repair)       REPAIR=1 ;;
  *) echo "مدل ناشناخته: $WHAT"; echo "یکی از: chronos chronos-base chronos2 timesfm moirai moment kronos both repair"; exit 2 ;;
esac

if [ "${REPAIR:-0}" = "1" ]; then
  verify_stack || true
  exit 0
fi

if [ -n "$PIP_PKG" ]; then
  echo "── نصب $PIP_PKG ─────────────────────────────────────────────────"
  # shellcheck disable=SC2086
  pip_install $PIP_PKG
fi
if [ -n "${PIP_EXTRA_PKGS:-}" ]; then
  # shellcheck disable=SC2086
  pip_install $PIP_EXTRA_PKGS
fi

if [ "$CLONE_KRONOS" = "1" ]; then
  echo "── گرفتن مخزن Kronos ────────────────────────────────────────────"
  if [ ! -d "$HOME/Kronos/model" ]; then
    git clone --depth 1 https://github.com/shiyu-coder/Kronos.git "$HOME/Kronos"
  fi
  "$PY" -c "import einops, safetensors" 2>/dev/null || \
    pip_install einops safetensors "huggingface_hub<1"
  echo "   (KRONOS_PATH پیش‌فرض ~/Kronos است؛ اگر جای دیگری بردی ست کن)"
fi


if [ -n "$WEIGHTS" ]; then
  echo "── وزن‌های مدل (بدون hub، با curl تا پروکسی SOCKS هم کار کند) ────"
  for repo in $WEIGHTS; do
    DEST_DIR="${TRADEAGENT_TSFM_CACHE:-$HOME/.cache/tradeagent/tsfm}/${repo//\//__}"
    if "$PY" -c "import sys; from tradeagent.tsfm import has_weights; sys.exit(0 if has_weights('$repo') else 1)" 2>/dev/null; then
      echo "   از قبل هست: $DEST_DIR"
      continue
    fi
    # مخزن به‌عنوان آرگومان (نه متغیر) — نسخهٔ قدیمی نام مدل را عوض نمی‌کرد
    if ! ./scripts/fetch-tsfm-model.sh "$repo"; then
      echo "   ⚠ دانلود $repo نشد. یک‌بار دستی با پروکسی:"
      echo "     TSFM_PROXY=socks5h://127.0.0.1:10808 ./scripts/fetch-tsfm-model.sh $repo"
      MISSING_WEIGHTS=1
    fi
  done
fi

"$PY" - <<'PYEOF'
import numpy, pandas, scipy, torch
print(f"   numpy {numpy.__version__} · pandas {pandas.__version__} · "
      f"scipy {scipy.__version__} · torch {torch.__version__}")
PYEOF
verify_stack

echo "── آزمون: کارت، سرعت، یک پیش‌بینی واقعی ─────────────────────────"
export PYTHONPATH="src${PYTHONPATH:+:$PYTHONPATH}"
# سنجش سالم بودن: اگر وزن نیامده بود این هم شکست می‌خورد، ولی نباید نصب را «ناموفق» جا بزند
"$PY" -m tradeagent.cli studio --tsfm-selftest --tsfm "$WHAT" || {
  if [ "$WHAT" = "moment" ]; then
    # MOMENT خودش می‌گوید فقط سر بازسازی آموزش دیده؛ سر forecast آموزش‌ندیده است
    echo "   ⚠ moment بار نشد (کارت ۶ گیگی/پروسهٔ دیگر) — عدد zero-shot آن هم معنا ندارد"
    echo "     اگر فقط برای کنجکاوی می‌خواهی: --tsfm moment --tsfm-device cpu --tsfm-stride 10"
    exit 0
  fi
  echo "   ⚠ آزمون بار کردن $WHAT رد شد — با TSFM_PROXY=… ./scripts/install-tsfm.sh $WHAT دوباره بزن"
  exit 1
}
