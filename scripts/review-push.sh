#!/usr/bin/env bash
# گزارش استودیو را کامیت و پوش می‌کند (تنها فایلی که از این مخزن باید دستی پوش شود).
set -euo pipefail
cd "$(dirname "$0")/.."

mkdir -p reports/studio
if [ ! -f reports/studio/review.md ]; then
  # اجراهای قبلی گزارش را در var/studio می‌نوشتند؛ همان را بردار
  newest=$(ls -t var/studio*/review.md var/studio/review.md 2>/dev/null | head -1 || true)
  if [ -n "${newest:-}" ]; then
    cp "$newest" reports/studio/review.md
    for ext in csv json; do
      [ -f "$(dirname "$newest")/review.$ext" ] && cp "$(dirname "$newest")/review.$ext" "reports/studio/review.$ext"
    done
    echo "گزارش از $newest برداشته شد."
  else
    echo "گزارشی نیست؛ اول اپ را اجرا کن و چند «قدم بعد» بزن: ./scripts/studio.sh --serve"
    exit 1
  fi
fi

git add -f reports/studio/review.md reports/studio/review.csv reports/studio/review.json
if git diff --cached --quiet; then
  echo "گزارش از آخرین پوش تغییری نکرده."
  exit 0
fi
git commit -q -m "review: $(date -u +%FT%TZ)" -- reports/studio
git push
echo "پوش شد: $(git log -1 --format='%h %s')"
