#!/usr/bin/env bash
# گرفتن وزن‌های مدل از HuggingFace با curl — چون hub پایتونی با پروکسی SOCKS کار نمی‌کند
# («Unknown scheme for proxy URL socks://…»). curl خودش socks5h را می‌فهمد.
#
#   ./scripts/fetch-tsfm-model.sh                              # Chronos-Bolt small
#   ./scripts/fetch-tsfm-model.sh amazon/chronos-bolt-base     # یک مدل
#   ./scripts/fetch-tsfm-model.sh google/timesfm-2.5-200m-pytorch \
#                                AutonLab/MOMENT-1-large       # چند مدل با هم
#   TSFM_PROXY=socks5h://127.0.0.1:10808 ./scripts/fetch-tsfm-model.sh …
#
# نتیجه در ~/.cache/tradeagent/tsfm/<org>__<model> می‌نشیند و اپ از همان‌جا می‌خواند (آفلاین).
# اسکریپت عمداً bash 3.2 (مک) را هم پشتیبانی می‌کند: هیچ آرایهٔ خالی‌ای باز نمی‌کند.
set -uo pipefail

CACHE_ROOT="${TRADEAGENT_TSFM_CACHE:-$HOME/.cache/tradeagent/tsfm}"
PROXY="${TSFM_PROXY:-${ALL_PROXY:-${all_proxy:-${HTTPS_PROXY:-${https_proxy:-}}}}}"
# hub پایتونی socks:// را نمی‌فهمد و curl هم socks5h می‌خواهد
case "$PROXY" in
  socks://*) PROXY="socks5h://${PROXY#socks://}" ;;
  socks5://*) PROXY="socks5h://${PROXY#socks5://}" ;;
esac

hf_curl() {
  if [ -n "$PROXY" ]; then curl --proxy "$PROXY" "$@"; else curl "$@"; fi
}

# فقط چیزهایی که برای اجرای مدل لازم است — نه README و عکس و نوتبوک
want_file() {
  case "$1" in
    *.md|*.png|*.jpg|*.jpeg|*.gif|*.webp|*.svg|*.ipynb|.gitattributes|*/figures/*) return 1 ;;
    config.json|*.safetensors|*.bin|*.pth|*.ckpt|*.pt|*.model|*.onnx) return 0 ;;
    tokenizer*|*tokenizer*|special_tokens*|vocab*|merges*|*.yaml|*.yml|*.json) return 0 ;;
    *) return 1 ;;
  esac
}

if [ -n "$PROXY" ]; then
  echo "── پروکسی: $PROXY ──────────────────────────────────────────────"
else
  echo "── بدون پروکسی (اگر کند شد: TSFM_PROXY=socks5h://127.0.0.1:10808) ──"
fi

fetch_one() {
  MODEL="$1"
  # نام پوشه باید با model_dir() در tsfm.py یکی باشد: <org>__<model>
  DEST="$CACHE_ROOT/${MODEL//\//__}"
  mkdir -p "$DEST"
  echo "── $MODEL → $DEST"
  if ! hf_curl -fsSL "https://huggingface.co/api/models/$MODEL" -o "$DEST/.meta.json"; then
    echo "   ✗ فهرست فایل‌ها نیامد (پروکسی/نام مدل/دسترسی)."
    return 1
  fi
  FILES=$(python3 - "$DEST/.meta.json" <<'PY'
import json, sys
try:
    meta = json.load(open(sys.argv[1], encoding="utf-8"))
except Exception:
    sys.exit(0)
for s in (meta.get("siblings") or []):
    name = s.get("rfilename", "")
    if name:
        print(name)
PY
)
  if [ -z "$FILES" ]; then
    echo "   ✗ فهرست فایل خالی بود."
    return 1
  fi
  # اگر safetensors هست، همان کافی است — bin هم‌ارز را نصف حجم بی‌خود دانلود نکن
  HAS_SAFE=0
  printf '%s\n' "$FILES" | grep -q '\.safetensors$' && HAS_SAFE=1
  FAILED=0
  while IFS= read -r f; do
    [ -z "$f" ] && continue
    want_file "$f" || continue
    if [ "$HAS_SAFE" = "1" ]; then
      case "$f" in *.bin) echo "   – $f (همان وزن‌ها به شکل safetensors هست)"; continue ;; esac
    fi
    mkdir -p "$DEST/$(dirname "$f")"
    if [ -s "$DEST/$f" ]; then
      echo "   ✓ $f (از قبل هست)"
      continue
    fi
    echo "   ↓ $f"
    if ! hf_curl -fL --retry 3 --retry-delay 2 -C - \
        "https://huggingface.co/$MODEL/resolve/main/$f" -o "$DEST/$f.part"; then
      echo "   ✗ $f دانلود نشد"
      rm -f "$DEST/$f.part"
      FAILED=1
      continue
    fi
    mv "$DEST/$f.part" "$DEST/$f"
  done <<EOF
$FILES
EOF
  BIG=$(find "$DEST" -type f -size +1M 2>/dev/null | head -3)
  if [ -z "$BIG" ]; then
    echo "   ✗ هیچ فایل وزنی بزرگ‌تر از ۱ مگابایت ننشست — مدل بی‌وزن می‌ماند."
    return 1
  fi
  [ "$FAILED" = "1" ] && { echo "   ⚠ بعضی فایل‌ها نیامد؛ یک‌بار دیگر همین دستور را بزن (ادامه می‌دهد)."; return 1; }
  du -sh "$DEST" 2>/dev/null | sed 's/^/   ✓ /'
  return 0
}

if [ "$#" -eq 0 ]; then
  set -- amazon/chronos-bolt-small
fi
RC=0
for m in "$@"; do
  fetch_one "$m" || RC=1
done
echo "── پایان. اپ خودش $CACHE_ROOT را می‌شناسد؛ دیگر به اینترنت نیاز نیست."
exit "$RC"
