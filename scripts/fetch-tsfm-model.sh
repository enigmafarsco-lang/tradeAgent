#!/usr/bin/env bash
# گرفتن وزن‌های مدل از HuggingFace با curl — چون hub پایتونی با پروکسی SOCKS کار نمی‌کند
# («Unknown scheme for proxy URL socks://…»). curl خودش socks5h را می‌فهمد.
#
#   ./scripts/fetch-tsfm-model.sh                       # Chronos-Bolt small
#   ./scripts/fetch-tsfm-model.sh amazon/chronos-bolt-base
#   TSFM_PROXY=socks5h://127.0.0.1:10808 ./scripts/fetch-tsfm-model.sh
#
# نتیجه در ~/.cache/tradeagent/tsfm/<org>__<model> می‌نشیند و اپ از همان‌جا می‌خواند (آفلاین).
set -euo pipefail
MODEL="${1:-amazon/chronos-bolt-small}"
FLAT="${MODEL//\//__}"
DEST="${TRADEAGENT_TSFM_CACHE:-$HOME/.cache/tradeagent/tsfm}/$FLAT"
PROXY="${TSFM_PROXY:-${ALL_PROXY:-${all_proxy:-${HTTPS_PROXY:-${https_proxy:-}}}}}"

PROXY_OPT=()
if [ -n "$PROXY" ]; then
  case "$PROXY" in
    socks*) PROXY_OPT=(--proxy "$PROXY") ;;
    http*) PROXY_OPT=(--proxy "$PROXY") ;;
  esac
  echo "── پروکسی: $PROXY ──────────────────────────────────────────────"
else
  echo "── بدون پروکسی ─────────────────────────────────────────────────"
fi

mkdir -p "$DEST"
echo "── فهرست فایل‌های $MODEL ────────────────────────────────────────"
curl -fsSL "${PROXY_OPT[@]}" "https://huggingface.co/api/models/$MODEL" -o /tmp/tsfm_meta.json

FILES=$(python3 - "$MODEL" <<'PY'
import json, sys
meta = json.load(open("/tmp/tsfm_meta.json", encoding="utf-8"))
sibs = meta.get("siblings") or []
for s in sibs:
    name = s.get("rfilename", "")
    if name and not name.startswith("."):
        print(name)
PY
)
if [ -z "$FILES" ]; then
  echo "  فهرست فایل خالی بود؛ پروکسی یا نام مدل را چک کن."
  exit 1
fi

echo "$FILES" | while read -r f; do
  [ -z "$f" ] && continue
  mkdir -p "$DEST/$(dirname "$f")"
  if [ -s "$DEST/$f" ]; then
    echo "   ✓ $f (از قبل هست)"
    continue
  fi
  echo "   ↓ $f"
  curl -fL --retry 3 --retry-delay 2 "${PROXY_OPT[@]}" \
    "https://huggingface.co/$MODEL/resolve/main/$f" -o "$DEST/$f"
done

echo "── آماده است: $DEST ────────────────────────────────────────────"
du -sh "$DEST" 2>/dev/null || true
echo "   اپ خودش همین پوشه را می‌شناسد؛ دیگر به اینترنت نیاز نیست."
