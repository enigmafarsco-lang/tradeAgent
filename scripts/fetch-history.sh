#!/usr/bin/env bash
# تاریخ M1 چند ساله را از ترمینال پیدا/خروجی می‌گیرد و می‌گوید با چه دستوری بسنجیم.
# دو روز لاگ تیک برای h120 فقط ۲۲ معاملهٔ مستقل می‌دهد؛ تاریخ بروکر این را حل می‌کند.
set -uo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PREFIX="${MT5_WINEPREFIX:-$HOME/Wine}"
export WINEPREFIX="$PREFIX"
export WINEARCH=win64

say() { printf '  %s\n' "$*"; }

summarize() {  # $1 = مسیر فایل یا پوشه
  "$HERE/.venv/bin/python" - "$1" <<'PY'
import sys
sys.path.insert(0, "src")
from tradeagent.history import load_bars, summary, discover
p = sys.argv[1]
files = discover(p)
try:
    cs = load_bars(p)
except Exception as exc:                 # noqa: BLE001
    print(f"  خوانده نشد: {exc}")
    raise SystemExit(1)
print(f"  {len(files)} فایل · {summary(cs)}")
PY
}

echo "══ تاریخ بروکر (M1) ══"

# ۱) هر CSV که از قبل هست
cands=()
for root in "$HOME/Downloads" "$HOME/trade-mcp" "$HOME/Documents" "$HERE/var"; do
  [[ -d "$root" ]] || continue
  while IFS= read -r f; do cands+=("$f"); done < <(
    find "$root" -maxdepth 6 -type f \( -iname '*.csv' -o -iname '*.tsv' \) \
         \( -iname '*xau*' -o -iname '*gold*' -o -iname '*XAUUSD*' \) 2>/dev/null | head -n 20)
done

# ۲) پوستخروجی اسکریپت MT5 داخل Wine
files_dir=""
while IFS= read -r d; do
  [[ -n "$d" ]] || continue
  files_dir="$d"
  while IFS= read -r f; do cands+=("$f"); done < <(
    find "$d/harvester/history" -maxdepth 2 -type f -iname '*.csv' 2>/dev/null | head -n 20)
  break
done < <(find "$PREFIX/drive_c" -maxdepth 9 -type d -path '*MQL5/Files' 2>/dev/null | head -n 5)

if [[ ${#cands[@]} -gt 0 ]]; then
  echo "  فایل تاریخ پیدا شد:"
  for f in "${cands[@]}"; do
    echo "  · $f"
    summarize "$f" || true
  done
  best="${cands[0]}"
  echo
  echo "  سنجش روی همین تاریخ:"
  echo "    ./scripts/sweep-report.sh            # با HISTORY=$best"
  echo "    یا:"
  echo "    HISTORY=\"$best\" ./scripts/sweep-report.sh"
  exit 0
fi

# ۳) تاریخ نبود → اسکریپت اکسپورت را بگذار و کامپایل کن
echo "  هیچ CSV تاریخی پیدا نشد. اسکریپت اکسپورت را آماده می‌کنم."

if [[ -z "$files_dir" ]]; then
  say "MQL5/Files پیدا نشد (MT5 نصب/اجرا نشده؟). تاریخ را دستی در MT5 اکسپورت کن:"
  say "  چارت XAUUSD_i → راست‌کلیک → Save As / Export bars → CSV در ~/Downloads"
  say "بعد: HISTORY=~/Downloads/<file>.csv ./scripts/sweep-report.sh"
  exit 1
fi

scripts_dir="$(dirname "$(dirname "$files_dir")")/Scripts"
mkdir -p "$scripts_dir" 2>/dev/null || true
src="$HERE/mt5/Scripts/ExportHistory.mq5"
if [[ -d "$scripts_dir" ]]; then
  cp -f "$src" "$scripts_dir/ExportHistory.mq5" && say "کپی شد: $scripts_dir/ExportHistory.mq5"
else
  say "پوشهٔ Scripts ترمینال پیدا نشد؛ فایل را دستی از mt5/Scripts کپی کن."
fi

editor=$(find "$PREFIX/drive_c" -maxdepth 8 -type f -iname 'metaeditor64.exe' 2>/dev/null | head -n 1 || true)
if [[ -n "$editor" && -f "$scripts_dir/ExportHistory.mq5" ]]; then
  win="Z:${scripts_dir//\//\\}/ExportHistory.mq5"
  say "کامپایل با MetaEditor…"
  wine "$editor" "/compile:$win" /log >/dev/null 2>&1 || true
  if [[ -f "$scripts_dir/ExportHistory.ex5" ]]; then
    say "✅ کامپایل شد: ExportHistory.ex5"
  else
    say "کامپایل خودکار نشد؛ در MetaEditor فایل را باز کن و F7 بزن."
  fi
fi

cat <<EOF

قدم آخر (یک بار، خودت):
  ۱. MT5 را باز کن و چارت XAUUSD_i روی M1 بگذار، کمی با Home عقب برو تا تاریخ دانلود شود.
  ۲. در پنجرهٔ Navigator → Scripts → ExportHistory را روی چارت بکش (InpDays = 730).
  ۳. برگرد لینوکس و همین دستور را دوباره بزن:
       ./scripts/fetch-history.sh
EOF
