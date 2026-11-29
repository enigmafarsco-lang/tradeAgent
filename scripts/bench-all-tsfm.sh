#!/usr/bin/env bash
# نصب و سنجش تک‌تک مدل‌های بنیادی سری‌زمانی روی لاگ خودت — یک دستور، همه‌چیز.
#
#   ./scripts/bench-all-tsfm.sh                        # هر هفت مدل
#   MODELS="timesfm moirai" ./scripts/bench-all-tsfm.sh # فقط چند مدل
#   HORIZONS=3,15 ./scripts/bench-all-tsfm.sh          # افق‌های کمتر = سریع‌تر
#   SKIP_INSTALL=1 ./scripts/bench-all-tsfm.sh         # فقط سنجش مدل‌های نصب‌شده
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
mkdir -p "$(dirname "$LOG")"

# نصب تک‌به‌تک: هر مدل مستقل. اگر یکی نصب نشد، بقیه ادامه می‌دهند.
for m in $MODELS; do
  if [ "${SKIP_INSTALL:-0}" = "1" ]; then continue; fi
  if "$PY" -c "import sys; from tradeagent.tsfm import installed; sys.exit(0 if installed('$m')[0] else 1)" 2>/dev/null; then
    echo "── $m: از قبل نصب است"
    continue
  fi
  echo "══ نصب $m ═══════════════════════════════════════════════════════"
  ./scripts/install-tsfm.sh "$m" >>"$LOG" 2>&1 || echo "   ⚠ نصب $m کامل نشد — رد می‌شوم"
done

echo ""
echo "══ سنجش همهٔ مدل‌های نصب‌شده روی $DATA ════════════════════════════"
./scripts/studio.sh --bench --data "$DATA" --predictor tsfm --tsfm all \
  --tsfm-horizons "$HORIZONS" 2>&1 | tee -a "$LOG"

echo ""
echo "لاگ کامل: $LOG"
echo "برای پر کردن چارت با هر مدل: ./scripts/studio.sh --serve --predictor tsfm --tsfm all"
