#!/usr/bin/env bash
# تاریخ M1 را از خود متاتریدر دانلود می‌کند، بدون هیچ کلی در MT5.
#
# چطور: سقف تعداد کندل در کانکتور (EA) و در سرور trade-mcp هر دو ۵۰۰۰/۱۰۰۰ است،
# پس یک درخواست بزرگ ممکن نیست. این اسکریپت سقف‌ها را بالا می‌برد، EA را
# کامپایل می‌کند (MT5 خودش EA را دوباره لود می‌کند) و بعد یک درخواست ۶۰۰ هزار
# کندلی می‌زند؛ همین درخواست باعث می‌شود ترمینال تاریخ را از سرور الپاری
# دانلود و در Bases/<server>/history/ کش کند.
set -uo pipefail
cd "$(dirname "$0")/.."
REPO="$PWD"

say()  { printf '  %s\n' "$*"; }
ok()   { printf '\033[1;32m✅ %s\033[0m\n' "$*"; }
bad()  { printf '\033[1;31m⛔ %s\033[0m\n' "$*"; }
step() { printf '\n\033[1;35m── %s\033[0m\n' "$*"; }

PREFIX="${MT5_WINEPREFIX:-$HOME/Wine}"
export WINEPREFIX="$PREFIX"

step "۱) پیدا کردن trade-mcp"
TMCP="${TRADE_MCP_DIR:-}"
if [ -z "$TMCP" ]; then
  for c in "$HOME/trade-mcp" "$HOME/Documents/GitHub/trade-mcp" "$HOME/.local/share/trade-mcp"; do
    [ -f "$c/pyproject.toml" ] && { TMCP="$c"; break; }
  done
fi
[ -n "$TMCP" ] || { bad "ریپوی trade-mcp پیدا نشد (TRADE_MCP_DIR بده)."; exit 1; }
say "  $TMCP"

step "۲) بالا بردن سقف کندل (EA و سرور)"
python3 - "$TMCP" <<'PY'
import re, shutil, sys
from pathlib import Path
root = Path(sys.argv[1])
ea = next(iter(root.glob("mt5-connector/*.mq5")), None)
srv = next(iter((root / "src").rglob("server.py")), None)
if ea:
    text = ea.read_text(encoding="utf-8", errors="replace")
    new = re.sub(r"(InpMaxRatesCount\s*=\s*)5000", r"\g<1>2000000", text)
    if new != text:
        shutil.copyfile(ea, ea.with_suffix(".mq5.bak"))
        ea.write_text(new, encoding="utf-8")
        print(f"  EA: {ea.name} → سقف ۲٬۰۰۰٬۰۰۰ (بکاپ .bak)")
    else:
        print(f"  EA: سقف از قبل بالاست")
else:
    print("  ! mt5-connector/*.mq5 پیدا نشد")
if srv:
    text = srv.read_text(encoding="utf-8")
    new = text.replace("min(int(count), 1000)", "min(int(count), 2000000)")
    if new != text:
        shutil.copyfile(srv, srv.with_suffix(".py.bak"))
        srv.write_text(new, encoding="utf-8")
        print(f"  سرور: {srv.name} → سقف ۲٬۰۰۰٬۰۰۰")
    else:
        print("  سرور: سقف از قبل بالاست")
PY

step "۳) کامپایل کانکتور با MetaEditor"
editor="$(find "$PREFIX/drive_c" -maxdepth 8 -type f -iname 'metaeditor64.exe' 2>/dev/null | head -n 1 || true)"
mq5="$(find "$PREFIX/drive_c" -maxdepth 9 -type f -iname 'TradeMCPConnector.mq5' 2>/dev/null | head -n 1 || true)"
if [ -z "$mq5" ]; then
  bad "TradeMCPConnector.mq5 داخل پیشوند Wine نیست. اول ./scripts/connect_trade_mcp.sh"
  exit 1
fi
if [ -z "$editor" ]; then
  bad "MetaEditor64.exe پیدا نشد."
  exit 1
fi
win="Z:${mq5//\//\\}"
ex5="${mq5%.mq5}.ex5"
log="${mq5%.mq5}.log"
log_win="Z:${log//\//\\}"
say "  فایل: $mq5"

runners=()
if [ -n "${DISPLAY:-}" ]; then
  say "  نمایش: $DISPLAY (همان ترمینال باز)"
elif command -v xvfb-run >/dev/null 2>&1; then
  runners=(xvfb-run -a)
  say "  نمایش ندارد؛ با xvfb"
else
  say "  نمایش ندارد و xvfb نیست؛ نصبش می‌کنم (یک بار رمز sudo)"
  sudo apt-get install -y -q xvfb >/dev/null 2>&1 && runners=(xvfb-run -a) || true
fi

# نصب MT5 پرتابل است (داده داخل پوشهٔ نصب)، پس MetaEditor هم معمولاً /portable می‌خواهد.
# چند ترکیب را امتحان می‌کنیم تا یکی ex5 بسازد.
try_compile() {   # $1 = توضیح، بقیه = سوییچ‌ها
  local label="$1"; shift
  rm -f "$ex5"
  printf '  تلاش: %s\n' "$label"
  "${runners[@]}" wine "$editor" "$@" "/compile:$win" "/log:$log_win" >/tmp/metahist.out 2>&1 || true
  if [ -f "$ex5" ]; then
    ok "کامپایل شد ($label) — MT5 خودش EA را دوباره لود می‌کند"
    return 0
  fi
  if [ -f "$log" ]; then
    sed -n '1,4p' "$log" | sed 's/^/    /'
  fi
  return 1
}

# مسیر با فاصله (Program Files) خودش مشکل‌ساز است؛ در /tmp (مسیر بی‌فاصله)
# کامپایل می‌کنیم و ex5 را برمی‌گردانیم.
mql5_dir="$(dirname "$(dirname "$mq5")")"          # ...\MQL5
build="/tmp/mt5build"
mkdir -p "$build"
cp -f "$mq5" "$build/"
bwin="Z:${build//\//\\}\\$(basename "$mq5")"
# /inc با فاصله در «Program Files» نصفه می‌شود؛ یک لینک بی‌فاصله به MQL5 می‌سازیم
ln -sfn "$mql5_dir" "$build/mql5"
incwin="Z:${build//\//\\}\\mql5"

try_build() {   # $1=توضیح، بقیه=سوییچ
  local label="$1"; shift
  rm -f "$build/$(basename "${mq5%.mq5}").ex5"
  printf '  تلاش: %s\n' "$label"
  "${runners[@]}" wine "$editor" "$@" "/inc:$incwin" "/compile:$bwin" \
      "/log:Z:${build//\//\\}\\compile.log" >/tmp/metahist.out 2>&1 || true
  local made="$build/$(basename "${mq5%.mq5}").ex5"
  if [ -f "$made" ]; then
    cp -f "$made" "$ex5"
    ok "کامپایل شد ($label) — MT5 خودش EA را دوباره لود می‌کند"
    return 0
  fi
  [ -f "$build/compile.log" ] && sed -n '1,5p' "$build/compile.log" | sed 's/^/    /'
  return 1
}

# اول ببینیم MetaEditor از خط فرمان اصلاً جواب می‌دهد
banner="$("${runners[@]}" wine "$editor" /? 2>&1 | grep -iv 'fixme\|err:' | head -n 2 | tr '\n' ' ')"
[ -n "$banner" ] && say "  MetaEditor: $banner"

# ترکیب با کوتیشن داخلی: بعضی نسخه‌های wine آرگومان‌های دارای فاصله را نمی‌بندند
try_quoted() {
  local label="$1"
  rm -f "$build/$(basename "${mq5%.mq5}").ex5"
  printf '  تلاش: %s\n' "$label"
  "${runners[@]}" wine "$editor" "/portable" "/compile:\"$bwin\"" \
      "/inc:\"$incwin\"" >/tmp/metahist.out 2>&1 || true
  local made="$build/$(basename "${mq5%.mq5}").ex5"
  if [ -f "$made" ]; then
    cp -f "$made" "$ex5"
    ok "کامپایل شد ($label)"
    return 0
  fi
  return 1
}

if try_build "tmp + inc بی‌فاصله" \
   || try_build "tmp + inc بی‌فاصله + portable" /portable \
   || try_quoted "کوتیشن داخلی" || try_build "tmp بی‌فاصله + portable" /portable \
   || try_build "tmp بی‌فاصله" \
   || try_compile "portable" /portable \
   || try_compile "بدون سوییچ" ; then
  :
else
  bad "کامپایل با MetaEditor از خط فرمان نشد."
  say "  · اگر MT5 باز است، یک بار ببند و دوباره (فایل ممکن است قفل باشد)"
  tail -n 4 /tmp/metahist.out | sed 's/^/    /'
  [ -f "$build/compile.log" ] && { say "  لاگ کامپایلر:"; tail -n 8 "$build/compile.log" | sed 's/^/    /'; }
  exit 1
fi

step "۴) کمی صبر تا EA دوباره وصل شود"
for i in $(seq 1 20); do
  sleep 2
  if ./scripts/studio.sh --history-pull /tmp/_probe.csv --history-count 100 >/dev/null 2>&1; then
    ok "پل زنده است"; break
  fi
  [ "$i" = 20 ] && say "  پل هنوز جواب نداد؛ مستقیم می‌روم سراغ تاریخ"
done

step "۵) درخواست تاریخ بزرگ (ترمینال از الپاری دانلود می‌کند)"
./scripts/studio.sh --history-pull var/history/XAUUSD_i_M1.csv --history-count "${HISTORY_COUNT:-600000}"
rc=$?
[ -f var/history/XAUUSD_i_M1.csv ] || { bad "فایل CSV ساخته نشد."; exit 1; }

cat <<EOF

قدم بعدی:
  HISTORY="$REPO/var/history/XAUUSD_i_M1.csv" CONTIGUOUS=1 MODELS=all STRIDE=5 ./scripts/sweep-report.sh

اگر تعداد کم آمد، درخواست دوباره هم همان را می‌دهد؛ MT5 در پس‌زمینه دانلود می‌کند،
چند دقیقه بعد همین اسکریپت را دوباره بزن تا عدد بزرگ‌تر شود.
EOF
exit $rc
