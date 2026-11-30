#!/usr/bin/env bash
# تاریخ M1 چند ساله را از ترمینال پیدا/خروجی می‌گیرد و می‌گوید با چه دستوری بسنجیم.
# دو روز لاگ تیک برای h120 فقط ۲۲ معاملهٔ مستقل می‌دهد؛ تاریخ بروکر این را حل می‌کند.
set -uo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PREFIX="${MT5_WINEPREFIX:-$HOME/Wine}"
export WINEPREFIX="$PREFIX"
export WINEARCH=win64

say() { printf '  %s\n' "$*"; }

count_bars() {  # $1 = مسیر → می‌نویسد: تعداد کندل‌ها | خلاصه. صفر = بار درست ندارد
  "$HERE/.venv/bin/python" - "$1" <<'PY' 2>/dev/null || echo "0"
import sys
sys.path.insert(0, "src")
from tradeagent.history import load_bars, summary
try:
    cs = load_bars(sys.argv[1])
except Exception:                        # noqa: BLE001
    print("0"); raise SystemExit(0)
print(f"{len(cs)}|{summary(cs)}")
PY
}

summarize() { local out; out="$(count_bars "$1")"; echo "  ${out#*|}"; }

echo "══ تاریخ بروکر (M1) ══"

# ۱) هر CSV که از قبل هست — فقط نام‌هایی که واقعاً بوی طلا/بارِ قیمتی می‌دهند
cands=()
for root in "$HOME/Downloads" "$HOME/trade-mcp" "$HOME/Desktop" "$HOME/Documents" "$HERE/var"; do
  [[ -d "$root" ]] || continue
  while IFS= read -r f; do cands+=("$f"); done < <(
    find "$root" -maxdepth 6 -type f \( -iname '*.csv' -o -iname '*.tsv' \) \
         \( -iname '*xau*' -o -iname '*xauusd*' -o -iname '*gold*m1*' -o -iname '*m1*gold*' \
            -o -iname '*bars*' -o -iname '*history*' \) 2>/dev/null | head -n 40)
done

# ۰) پوشهٔ دادهٔ MT5 را از خود پل بپرس (trade-mcp: mt5_status → terminal_info.data_path)
data_path=""
if out="$("$HERE/scripts/studio.sh" --history-where 2>/dev/null)"; then
  data_path="$(printf '%s\n' "$out" | sed -n 's/^  روی لینوکس: //p' | head -n 1)"
  printf '%s\n' "$out" | grep -E '^  (ترمینال|داده|·|هیچ)' | sed 's/^/  /' || true
fi
if [[ -n "$data_path" && -d "$data_path" ]]; then
  while IFS= read -r f; do
    [[ -n "$f" ]] && cands+=("$f")
  done < <(find "$data_path/bases" -maxdepth 6 -type f -iname '*.hcc' 2>/dev/null | grep -i xau | head -n 40)
fi

# ۱.۵) تاریخ خود ترمینال: bases/<server>/history/<symbol>/*.hcc — بدون هیچ کلیک
while IFS= read -r f; do
  [[ -n "$f" ]] && cands+=("$f")
done < <(find "$PREFIX/drive_c" -maxdepth 12 -type f -iname '*.hcc' -path '*history*' 2>/dev/null          | grep -i 'xau' | head -n 40)

# ۲) پوستخروجی اسکریپت MT5 داخل Wine
files_dir=""
while IFS= read -r d; do
  [[ -n "$d" ]] || continue
  files_dir="$d"
  while IFS= read -r f; do cands+=("$f"); done < <(
    find "$d/harvester/history" -maxdepth 2 -type f -iname '*.csv' 2>/dev/null | head -n 20)
  break
done < <(find "$PREFIX/drive_c" -maxdepth 9 -type d -path '*MQL5/Files' 2>/dev/null | head -n 5)

# فقط فایلی که واقعاً «بار» دارد (≥ ۵۰۰ کندل) قبول می‌شود؛ هر CSV با اسم gold نه
best=""
best_n=0
good=()
for f in "${cands[@]:-}"; do
  [[ -n "$f" ]] || continue
  out="$(count_bars "$f")"
  n="${out%%|*}"
  [[ "$n" =~ ^[0-9]+$ ]] || continue
  if [[ "$n" -ge 500 ]]; then
    good+=("$f")
    if [[ "$n" -gt "$best_n" ]]; then best="$f"; best_n="$n"; fi
  fi
done
# .hcc یعنی تاریخ خود ترمینال: پوشهٔ نماد را بده تا همهٔ سال‌ها با هم بیایند
if [[ "$best" == *.hcc ]]; then best="$(dirname "$best")"; fi

if [[ ${#good[@]} -gt 0 ]]; then
  echo "  فایل تاریخ پیدا شد:"
  for f in "${good[@]}"; do
    echo "  · $f"
    summarize "$f"
  done
  echo
  echo "  سنجش روی همین تاریخ:"
  echo "    HISTORY=\"$best\" STRIDE=5 HORIZONS=15,60,120 ./scripts/sweep-report.sh"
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

editor=$(find "$PREFIX/drive_c" -maxdepth 8 -type f \( -iname 'metaeditor64.exe' -o -iname 'metaeditor.exe' \) 2>/dev/null | head -n 1 || true)
if [[ -n "$editor" && -f "$scripts_dir/ExportHistory.mq5" ]]; then
  win="Z:${scripts_dir//\//\\}/ExportHistory.mq5"
  log="${scripts_dir}/ExportHistory.log"
  rm -f "$scripts_dir/ExportHistory.ex5" "$log"
  say "کامپایل با $(basename "$editor")…"
  runner=()
  command -v xvfb-run >/dev/null 2>&1 && runner=(xvfb-run -a)   # MetaEditor حتی headless هم X می‌خواهد
  "${runner[@]}" wine "$editor" "/compile:$win" "/log:$log" >/tmp/metaeditor.out 2>&1 || true
  [[ -f "$log" ]] && { echo "  --- گزارش MetaEditor ---"; sed -n '1,20p' "$log" | sed 's/^/  /'; }
  if [[ -f "$scripts_dir/ExportHistory.ex5" ]]; then
    say "✅ کامپایل شد: ExportHistory.ex5"
  else
    if [[ -s /tmp/metaeditor.out ]]; then
      echo "  --- خروجی MetaEditor ---"
      tail -n 8 /tmp/metaeditor.out | sed 's/^/  /'
    fi
    command -v xvfb-run >/dev/null 2>&1 || say "نکته: xvfb نصب نیست و MetaEditor بدون نمایش اجرا نمی‌شود — ولی لازمش نداری، پایین را بخوان."
    say "دستی (اختیاری): MetaEditor → ExportHistory.mq5 → F7"
  fi
fi

cat <<EOF

مهم‌ترین کار (بدون هیچ کامپایلی) — تاریخ را خود ترمینال دانلود کند:
  ۱. MT5 را باز کن، چارت XAUUSD_i را روی M1 بگذار.
  ۲. چند بار Home بزن تا کندل‌های قدیمی بالا بیایند (MT5 از الپاری می‌گیرد و در
     bases/<server>/history/XAUUSD_i/*.hcc می‌نویسد).
  ۳. همین دستور را دوباره بزن:
       ./scripts/fetch-history.sh
  اسکریپت خودش .hcc را می‌خواند؛ اکسپورت و کامپایل لازم نیست.

اگر خواستی بازهٔ دقیق ۷۳۰ روز را با اسکریپت بگیری (اختیاری):
  Navigator → Scripts → ExportHistory  (اگر .ex5 نبود، در MetaEditor F7)
EOF
