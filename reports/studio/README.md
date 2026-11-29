# گزارش استودیو برای پوش

هر بار که در اپ «قدم بعد» را می‌زنی، این سه فایل بازنویسی می‌شوند:

- `review.md` — گزارش خوانا (دقت، مقایسه با «همیشه بالا»، به‌تفکیک ساعت و منبع)
- `review.csv` — هر تصمیم در یک خط
- `review.json` — همان داده برای پردازش

`var/` در `.gitignore` است، پس گزارش‌ها عمداً اینجا نوشته می‌شوند. خودِ فایل‌های گزارش هم
در `.gitignore` هستند تا اجرای آزمایشی ناخواسته کامیتشان نکند؛ پوش فقط با اسکریپت:

```bash
git add reports/studio && git commit -m "review: $(date -u +%FT%TZ)" && git push
```

## اگر `git pull` گفت «untracked files would be overwritten»

یعنی نسخهٔ محلی گزارش با نسخهٔ مخزن جابه‌جا می‌شود. یک بار پاکش کن و بعد پول:

```bash
rm -f reports/studio/review.md reports/studio/review.csv reports/studio/review.json
git pull --ff-only
```

فایل‌ها با اولین «قدم بعد» در اپ دوباره ساخته می‌شوند. برای پوش هم فقط:

```bash
./scripts/review-push.sh
```
