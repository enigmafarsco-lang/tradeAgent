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

if [ "$WHAT" = "chronos" ] || [ "$WHAT" = "both" ]; then
  echo "── نصب chronos-forecasting ──────────────────────────────────────"
  "$PY" -c "import chronos" 2>/dev/null || pip_install "chronos-forecasting>=1.5"

  # venv با --system-site-packages ساخته می‌شود، پس numpy تازه روی numpy 1.26 سیستم سوار
  # می‌شود و scipy سیستمی با «cannot import name 'Inf'» می‌ترکد. numpy 1.x را برمی‌گردانیم
  # و pandas را هم در شاخهٔ ۲ نگه می‌داریم (chronos با pandas 3 آزمایش نشده).
  NEED_FIX="$("$PY" - <<'PYEOF' 2>/dev/null || echo 1
import numpy
print(1 if int(numpy.__version__.split(".")[0]) >= 2 else 0)
PYEOF
)"
  if [ "$NEED_FIX" = "1" ]; then
    echo "── برگرداندن numpy به ۱.x (سازگاری با scipy سیستمی) ─────────────"
    pip_install "numpy<2" "pandas<3"
  fi
fi

if [ "$WHAT" = "kronos" ] || [ "$WHAT" = "both" ]; then
  echo "── گرفتن مخزن Kronos ────────────────────────────────────────────"
  if [ ! -d "$HOME/Kronos/model" ]; then
    git clone --depth 1 https://github.com/shiyu-coder/Kronos.git "$HOME/Kronos"
  fi
  pip_install -r "$HOME/Kronos/requirements.txt"
  echo "   (KRONOS_PATH پیش‌فرض ~/Kronos است؛ اگر جای دیگری بردی ست کن)"
fi

if [ "$WHAT" = "chronos" ] || [ "$WHAT" = "both" ]; then
  echo "── وزن‌های مدل (بدون hub، با curl تا پروکسی SOCKS هم کار کند) ────"
  MODEL_ID="${TSFM_MODEL:-amazon/chronos-bolt-small}"
  DEST_DIR="${TRADEAGENT_TSFM_CACHE:-$HOME/.cache/tradeagent/tsfm}/${MODEL_ID//\//__}"
  if [ -s "$DEST_DIR/config.json" ]; then
    echo "   از قبل هست: $DEST_DIR"
  else
    ./scripts/fetch-tsfm-model.sh "$MODEL_ID" || {
      echo "   ⚠ دانلود نشد. یک‌بار دستی امتحان کن:"
      echo "     TSFM_PROXY=socks5h://127.0.0.1:10808 ./scripts/fetch-tsfm-model.sh"
    }
  fi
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
if [ "$WHAT" = "kronos" ]; then
  exec "$PY" -m tradeagent.cli studio --tsfm-selftest --tsfm kronos
fi
exec "$PY" -m tradeagent.cli studio --tsfm-selftest --tsfm chronos
