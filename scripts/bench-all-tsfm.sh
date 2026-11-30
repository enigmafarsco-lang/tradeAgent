#!/usr/bin/env bash
# نصب و سنجش تک‌تک مدل‌های بنیادی سری‌زمانی روی لاگ خودت — یک دستور، همه‌چیز.
#
#   ./scripts/bench-all-tsfm.sh                        # هر هفت مدل
#   MODELS="timesfm moirai" ./scripts/bench-all-tsfm.sh # فقط چند مدل
#   HORIZONS=3,15 ./scripts/bench-all-tsfm.sh          # افق‌های کمتر = سریع‌تر
#   SKIP_INSTALL=1 ./scripts/bench-all-tsfm.sh         # فقط سنجش مدل‌های نصب‌شده
#   TSFM_PROXY=socks5h://127.0.0.1:10808 ./scripts/bench-all-tsfm.sh   # با پروکسی
#
# خروجی هم روی صفحه می‌آید و هم در $HOME/trade-mcp/tsfm-bench.log جمع می‌شود.
set -uo pipefail
cd "$(dirname "$0")/.."

PY=".venv/bin/python"
[ -x "$PY" ] || PY="python3"
export PYTHONPATH="src${PYTHONPATH:+:$PYTHONPATH}"

DATA="${DATA:-$HOME/trade-mcp/logs}"
LOG="${LOG:-$HOME/trade-mcp/tsfm-bench.log}"
MODELS="${MODELS:-chronos chronos-base chronos2 timesfm moirai moment kronos}"
HORIZONS="${HORIZONS:-1,3,5,10,15}"
SKIP_INSTALL="${SKIP_INSTALL:-0}"
mkdir -p "$(dirname "$LOG")"

state() {   # state <مدل> → pkg|weights (0/1 0/1)
  "$PY" - "$1" <<'PY' 2>/dev/null || echo "0 0"
import sys
from tradeagent.tsfm import installed, missing_weights
ok, _ = installed(sys.argv[1])
print(f"{1 if ok else 0} {0 if ok and missing_weights(sys.argv[1]) else 1}")
PY
}

# بدون کارت، حتی شروع نکن — روی CPU چند ساعت طول می‌کشد و او برای GPU پول داده
if [ "${ALLOW_CPU:-0}" != "1" ]; then
  if ! ./scripts/studio.sh --gpu-check; then
    echo ""
    echo "── کارت لود نیست؛ یک بار خودکار ترمیمش می‌کنم (رمز sudo لازم است) ──"
    ./scripts/gpu-recover.sh || true
    if ./scripts/studio.sh --gpu-check; then
      echo "✅ کارت برگشت."
    else
    echo "⛔ کارت CUDA در دسترس نیست؛ سنجش شروع نشد."
    echo "   بعد از رفع (بالا را بخوان) همین دستور را دوباره بزن."
    echo "   اگر آگاهانه CPU می‌خواهی: ALLOW_CPU=1 ./scripts/bench-all-tsfm.sh"
    exit 2
    fi
  fi
fi

# اگر نصب قبلی پشتهٔ مشترک را شکسته باشد (numpy ۲ / scipy تازه)، اول ترمیم می‌کنیم
./scripts/install-tsfm.sh repair 2>&1 | grep -E "✅|✗|⚠" || true

READY=""
for m in $MODELS; do
  read -r PKG WTS <<<"$(state "$m")"
  # هر مدل «نصب-بعد-سنجش» می‌شود: نصب سریع است و همان بار اول ثابت می‌کند مدل بالا می‌آید
  if [ "$SKIP_INSTALL" != "1" ]; then
    echo "══ نصب $m ═══════════════════════════════════════════════════════"
    # خروجی زنده روی صفحه (نه فقط در لاگ) — بدون سطرهای تکراری pip
    ./scripts/install-tsfm.sh "$m" 2>&1 | tee -a "$LOG" \
      | grep -vE "Requirement already satisfied|already satisfied|^\s*$" || true
    if [ "${PIPESTATUS[0]}" != "0" ]; then
      echo "   ⚠ $m نصب نشد — رد می‌شوم. دلیل (سه خط آخر):"
      tail -n 3 "$LOG" | sed 's/^/     /'
      continue
    fi
    read -r PKG WTS <<<"$(state "$m")"
  fi
  if [ "$PKG" = "0" ]; then
    echo "── $m: بسته نصب نیست — رد"
    continue
  fi
  if [ "$WTS" = "0" ]; then
    echo "── $m: وزن‌ها نیامده — رد. یک‌بار:"
    "$PY" -c "from tradeagent.tsfm import fetch_hint; print('   ' + fetch_hint('$m'))"
    continue
  fi
  echo "── $m: آماده"
  READY="$READY $m"
done

if [ -z "${READY// /}" ]; then
  echo "هیچ مدلی آماده نشد. با ./scripts/studio.sh --tsfm-list وضعیت را ببین."
  exit 1
fi

echo ""
echo "══ سنجش${READY} روی $DATA ═════════════════════════════════════════"
./scripts/studio.sh --bench --data "$DATA" --predictor tsfm --tsfm all \
  --tsfm-horizons "$HORIZONS" 2>&1 | tee -a "$LOG"

echo ""
echo "لاگ کامل: $LOG"
echo "برای پر کردن چارت با هر مدل: ./scripts/studio.sh --serve --predictor tsfm --tsfm all"
