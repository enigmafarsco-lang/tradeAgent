#!/usr/bin/env bash
# سنجش همهٔ مدل‌های بنیادی روی کارت + ساختن گزارش و پوش کردنش.
# وقتی کارت نباشد شروع نمی‌کند.
#
#   ./scripts/sweep-report.sh                        # همه، افق ۱،۳،۱۵،۶۰،۱۲۰
#   HORIZONS=1,15 MODELS=timesfm ./scripts/sweep-report.sh
#
# گزارش در reports/tsfm-sweep-<زمان>.md می‌نشیند و اگر بتواند، خودش push می‌کند.
set -uo pipefail
cd "$(dirname "$0")/.."

HORIZONS="${HORIZONS:-1,3,15,60,120}"
MODELS="${MODELS:-all}"
HISTORY="${HISTORY:-}"
STRIDE="${STRIDE:-1}"
contig=()
[[ "${CONTIGUOUS:-0}" == "1" ]] && contig=(--tsfm-contiguous)
hist=()
[[ -n "$HISTORY" ]] && hist=(--history "$HISTORY")
DATA="${DATA:-$HOME/trade-mcp/logs}"
STAMP="$(date -u +%Y-%m-%dT%H%MZ)"
OUT="reports/tsfm-sweep-${STAMP}.md"
mkdir -p reports
LOG="$(mktemp)"

printf '\033[1;35m══ کارت ══\033[0m\n'
if [ "${SKIP_GPU_CHECK:-0}" != "1" ]; then
  if ! ./scripts/studio.sh --gpu-check; then
    printf '\033[1;33m── کارت لود نیست؛ یک بار خودکار ترمیمش می‌کنم (رمز sudo لازم است) ──\033[0m\n'
    ./scripts/gpu-recover.sh || true
    if ! ./scripts/studio.sh --gpu-check; then
      printf '\033[1;31m⛔ کارت برنگشت؛ سنجش شروع نشد.\033[0m\n'
      exit 2
    fi
  fi
fi

printf '\n\033[1;35m══ سنجش: %s · افق %s ══\033[0m\n' "$MODELS" "$HORIZONS"
./scripts/studio.sh --bench --tsfm-only --data "$DATA" --predictor tsfm \
  --tsfm "$MODELS" "${hist[@]}" --tsfm-stride "$STRIDE" "${contig[@]}" --tsfm-horizons "$HORIZONS" "$@" 2>&1 | tee "$LOG"

{
  echo "# سنجش مدل‌های بنیادی — ${STAMP}"
  echo ""
  echo "## دستگاه"
  echo '```'
  ./scripts/studio.sh --gpu-check 2>&1 || true
  echo '```'
  echo ""
  echo "افق‌ها: ${HORIZONS} · هزینهٔ هر معامله در جدول دیوار لحاظ شده است."
  echo ""
  echo "## جدول"
  echo ""
  grep -E '^\s+\|' "$LOG" | sed 's/^  //' || echo "_جدولی تولید نشد_"
  echo ""
  echo "## خواندن جدول"
  echo ""
  echo "- **فاصله** منفی (✅) یعنی دقت از دیوار سربه‌سر رد شده است."
  echo "- **t بدون هم‌پوشانی** فقط تصمیم‌هایی را می‌شمارد که افقشان روی هم نمی‌افتد."
  echo "  در افق ۱۲۰ هر تصمیم ۱۲۰ دقیقهٔ بعد را می‌بیند، پس ۳۰۰۰ تصمیم پشت‌سرهم"
  echo "  فقط ~۲۵ بلوک مستقل است؛ t زیر ۲ یعنی شانس."
} > "$OUT"

printf '\n\033[1;35m══ گزارش ══\033[0m\n'
echo "  $OUT"

if [ "${NO_PUSH:-0}" = "1" ]; then
  echo "  (پوش نکردم: NO_PUSH=1)"
  exit 0
fi
git add "$OUT" 2>/dev/null
git -c user.name="tradeagent" -c user.email="tradeagent@localhost" \
  commit -q -m "report: سنجش مدل‌های بنیادی $STAMP ($HORIZONS)" 2>/dev/null
if GIT_TERMINAL_PROMPT=0 git push -q origin HEAD 2>/dev/null; then
  printf '\033[1;32m✅ گزارش پوش شد — من از گیت می‌خوانمش.\033[0m\n'
else
  printf '\033[1;33m⚠ پوش نشد (دسترسی گیت). همین فایل را بفرست: %s\033[0m\n' "$OUT"
fi
