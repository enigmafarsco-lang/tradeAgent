#!/usr/bin/env bash
# نصب مدل بنیادی (pretrained) برای استودیو — یک‌بار، بعد از آن همه‌چیز آفلاین کار می‌کند.
#
#   ./scripts/install-tsfm.sh            # Chronos-Bolt (آمازون، ۴۸M) — سبک‌ترین راه
#   ./scripts/install-tsfm.sh kronos     # Kronos (مخصوص کندل، ۲۴.۷M) + مخزنش
#   ./scripts/install-tsfm.sh both
#
# torch با CUDA نصب می‌شود تا روی RTX 4060 اجرا شود، نه CPU.
set -euo pipefail
cd "$(dirname "$0")/.."

PY=".venv/bin/python"
[ -x "$PY" ] || PY="python3"
WHAT="${1:-chronos}"

echo "── نصب torch (CUDA 12.4) ─────────────────────────────────────────"
"$PY" -m pip install --upgrade pip >/dev/null
"$PY" -m pip install torch --index-url https://download.pytorch.org/whl/cu124

if [ "$WHAT" = "chronos" ] || [ "$WHAT" = "both" ]; then
  echo "── نصب chronos-forecasting ──────────────────────────────────────"
  "$PY" -m pip install "chronos-forecasting>=1.5"
fi

if [ "$WHAT" = "kronos" ] || [ "$WHAT" = "both" ]; then
  echo "── گرفتن مخزن Kronos ────────────────────────────────────────────"
  if [ ! -d "$HOME/Kronos/model" ]; then
    git clone --depth 1 https://github.com/shiyu-coder/Kronos.git "$HOME/Kronos"
  fi
  "$PY" -m pip install -r "$HOME/Kronos/requirements.txt"
  echo "   (KRONOS_PATH پیش‌فرض ~/Kronos است؛ اگر جای دیگری بردی ست کن)"
fi

echo "── آزمون: کارت، سرعت، یک پیش‌بینی واقعی ─────────────────────────"
export PYTHONPATH="src${PYTHONPATH:+:$PYTHONPATH}"
if [ "$WHAT" = "kronos" ]; then
  exec "$PY" -m tradeagent.cli studio --tsfm-selftest --tsfm kronos
fi
exec "$PY" -m tradeagent.cli studio --tsfm-selftest --tsfm chronos
