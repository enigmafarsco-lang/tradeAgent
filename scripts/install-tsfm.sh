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
                # jaxtyping 0.3 خودش jax می‌خواهد؛ بدون آن uni2ts اصلاً import نمی‌شود
                PIP_EXTRA_PKGS="gluonts lightning jaxtyping einops hydra-core jax"
                WEIGHTS="Salesforce/moirai-1.0-R-small" ;;
  moment)       PIP_PKG="--no-deps momentfm";         WEIGHTS="AutonLab/MOMENT-1-large" ;;
  kronos)       CLONE_KRONOS=1; WEIGHTS="NeoQuasar/Kronos-small NeoQuasar/Kronos-Tokenizer-base" ;;
  both)         PIP_PKG="chronos-forecasting>=1.5"; WEIGHTS="amazon/chronos-bolt-small"
                CLONE_KRONOS=1 ;;
  *) echo "مدل ناشناخته: $WHAT"; echo "یکی از: chronos chronos-base chronos2 timesfm moirai moment kronos both"; exit 2 ;;
esac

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

# venv با --system-site-packages ساخته می‌شود، پس numpy تازه روی numpy 1.26 سیستم سوار
# می‌شود و scipy سیستمی با «cannot import name 'Inf'» می‌ترکد. numpy 1.x را برمی‌گردانیم.
echo "── پین کردن پشتهٔ مشترک (تا نصب یک مدل، مدل قبلی را نشکند) ──────"
pip_install "numpy>=1.26.4,<2" "pandas<3" "transformers<6,>=4.41" "huggingface_hub>=0.28" || true

NEED_FIX="$("$PY" - <<'PYEOF' 2>/dev/null || echo 1
import numpy
print(1 if int(numpy.__version__.split(".")[0]) >= 2 else 0)
PYEOF
)"
if [ "$NEED_FIX" = "1" ]; then
  echo "── برگرداندن numpy به ۱.x (سازگاری با scipy سیستمی) ─────────────"
  pip_install "numpy<2" "pandas<3"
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

echo "── آزمون سالم بودن زنجیرهٔ واردات ───────────────────────────────"
"$PY" - <<'PYEOF'
import numpy, pandas, scipy  # noqa: F401
import torch
import chronos  # noqa: F401
print(f"   numpy {numpy.__version__} · pandas {pandas.__version__} · "
      f"scipy {scipy.__version__} · torch {torch.__version__}")
PYEOF

echo "── آزمون: کارت، سرعت، یک پیش‌بینی واقعی ─────────────────────────"
export PYTHONPATH="src${PYTHONPATH:+:$PYTHONPATH}"
# سنجش سالم بودن: اگر وزن نیامده بود این هم شکست می‌خورد، ولی نباید نصب را «ناموفق» جا بزند
"$PY" -m tradeagent.cli studio --tsfm-selftest --tsfm "$WHAT" || {
  echo "   ⚠ آزمون بار کردن $WHAT رد شد — با TSFM_PROXY=… ./scripts/install-tsfm.sh $WHAT دوباره بزن"
  exit 1
}
