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

step "۲.۵) تزریق «دامپ تاریخ» در کانکتور (چون پل ممکن است مشغول باشد)"
python3 - "$PREFIX" <<'PY'
import re, sys
from pathlib import Path
prefix = Path(sys.argv[1]).expanduser()
mq5s = list(prefix.glob("drive_c/**/MQL5/Experts/TradeMCPConnector.mq5"))
if not mq5s:
    print("  ! کانکتور پیدا نشد"); raise SystemExit(0)
f = mq5s[0]
text = f.read_text(encoding="utf-8", errors="replace")
if "TRADEAGENT_HISTORY_DUMP" in text:
    print("  از قبل تزریق شده"); raise SystemExit(0)
dump = r"""
//+------------------------------------------------------------------+
//| TRADEAGENT_HISTORY_DUMP — یک بار تاریخ M1 را می‌نویسد و MT5 را    |
//| وادار می‌کند تاریخ را از سرور بروکر دانلود کند (بدون کلیک).        |
//+------------------------------------------------------------------+
void TradeAgentDumpHistory()
{
   MqlRates r[];
   datetime to = TimeCurrent();
   datetime from = to - (datetime)730 * 86400;
   int n = CopyRates(_Symbol, PERIOD_M1, from, to, r);
   PrintFormat("TradeAgentDumpHistory: %s M1 -> %d bars (err=%d)", _Symbol, n, GetLastError());
   if(n <= 0) return;
   FolderCreate("harvester");
   FolderCreate("harvester\\history");
   string name = StringFormat("harvester\\history\\%s_M1.csv", _Symbol);
   int fh = FileOpen(name, FILE_WRITE|FILE_TXT|FILE_ANSI);
   if(fh == INVALID_HANDLE) { Print("dump: file open failed ", GetLastError()); return; }
   FileWriteString(fh, "Date,Time,Open,High,Low,Close,TickVolume\n");
   int w = 0;
   for(int i=0;i<n;i++)
   {
      FileWriteString(fh, StringFormat("%s,%s,%.3f,%.3f,%.3f,%.3f,%d\n",
         TimeToString(r[i].time, TIME_DATE), TimeToString(r[i].time, TIME_MINUTES),
         r[i].open, r[i].high, r[i].low, r[i].close, (int)r[i].tick_volume));
      w++;
   }
   FileClose(fh);
   PrintFormat("TradeAgentDumpHistory: wrote %d bars -> %s", w, name);
}
"""
text2 = text + dump
pat = re.compile(r"(void\s+On(?:Tick|Timer|Init)\s*\([^)]*\)\s*\{)")
m = pat.search(text2)
if not m:
    print("  ! هیچ‌کدام از OnTick/OnTimer/OnInit پیدا نشد؛ تزریق انجام نشد")
else:
    hook = ("\n   static bool _taDumped=false;\n"
            "   if(!_taDumped){ _taDumped=true; TradeAgentDumpHistory(); }\n")
    text2 = text2[:m.end()] + hook + text2[m.end():]
    f.write_text(text2, encoding="utf-8")
    print(f"  تزریق شد در {f.name} ({m.group(0).split(chr(32))[1].split('(')[0]} → TradeAgentDumpHistory)")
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

step "۵) صبر برای فایل دامپ تاریخ از خود کانکتور"
files_dir="$(find "$PREFIX/drive_c" -maxdepth 9 -type d -path '*MQL5/Files' 2>/dev/null | head -n 1)"
dump_csv="${files_dir:-/nonexistent}/harvester/history/XAUUSD_i_M1.csv"
found=0
for i in $(seq 1 72); do                 # تا ۶ دقیقه: دانلود ۷۳۰ روز طول می‌کشد
  if [ -s "$dump_csv" ]; then found=1; break; fi
  [ $((i % 12)) = 0 ] && say "  … منتظر دامپ ($((i * 5)) ثانیه)"
  sleep 5
done
if [ "$found" = "1" ]; then
  ok "فایل دامپ ساخته شد: $dump_csv"
  mkdir -p var/history && cp -f "$dump_csv" var/history/XAUUSD_i_M1.csv
  wc -l < var/history/XAUUSD_i_M1.csv | sed 's/^/    خطوط: /'
  say "  سنجش: HISTORY=\"$REPO/var/history/XAUUSD_i_M1.csv\" CONTIGUOUS=1 ./scripts/sweep-report.sh"
  exit 0
fi
say "  فایل دامپ نیامد (MT5 ممکن است باز نباشد یا کندل تازه نرسیده)؛ از راه پل امتحان می‌کنم."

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
