//+------------------------------------------------------------------+
//| ExportHistory.mq5 — خروجی M1 چند سال گذشته در یک CSV            |
//| بارهای ترمینال (تاریخ الپاری) را می‌نویسد تا GNU/Linux سمت ما     |
//| بدون GUI و بدون اکسپورت دستی بخواند.                             |
//| مسیر خروجی: MQL5/Files/harvester/history/<symbol>_M1.csv         |
//+------------------------------------------------------------------+
#property script_show_inputs
#property strict

input string InpSymbol = "XAUUSD_i";   // نماد
input int    InpDays   = 730;          // چند روز گذشته (۲ سال)
input int    InpChunk  = 0;            // ۰ = همه در یک فایل

void OnStart()
  {
   string sym = InpSymbol;
   if(!SymbolSelect(sym, true))
     {
      PrintFormat("نماد %s در Market Watch نیست", sym);
      return;
     }

   datetime to   = TimeCurrent();
   datetime from = to - (datetime)(InpDays > 0 ? InpDays : 730) * 86400;

   // اول مطمئن شو تاریخ در ترمینال هست
   int have = Bars(sym, PERIOD_M1, from, to);
   PrintFormat("%s M1 در بازه: %d بار (از %s تا %s)", sym, have,
               TimeToString(from, TIME_DATE), TimeToString(to, TIME_DATE));
   if(have < 1000)
      PrintFormat("هشدار: تاریخ کم است. در MT5 چارت M1 را باز کن و با Home/PageUp عقب برو "
                  "تا تاریخ دانلود شود، بعد این اسکریپت را دوباره اجرا کن.");

   MqlRates rates[];
   int n = CopyRates(sym, PERIOD_M1, from, to, rates);
   if(n <= 0)
     {
      PrintFormat("CopyRates صفر برگرداند (خطا %d)", GetLastError());
      return;
     }

   FolderCreate("harvester");
   FolderCreate("harvester\\history");

   string name = StringFormat("harvester\\history\\%s_M1.csv", sym);
   int fh = FileOpen(name, FILE_WRITE | FILE_TXT | FILE_ANSI);
   if(fh == INVALID_HANDLE)
     {
      PrintFormat("فایل باز نشد (خطا %d)", GetLastError());
      return;
     }

   FileWriteString(fh, "Date,Time,Open,High,Low,Close,TickVolume\n");
   int written = 0;
   for(int i = 0; i < n; i++)
     {
      // فیلتر آخر هفته/بسته‌بودن
      if(rates[i].tick_volume <= 0 && rates[i].real_volume <= 0)
         continue;
      FileWriteString(fh, StringFormat("%s,%s,%.3f,%.3f,%.3f,%.3f,%d\n",
                       TimeToString(rates[i].time, TIME_DATE),
                       TimeToString(rates[i].time, TIME_MINUTES),
                       rates[i].open, rates[i].high, rates[i].low, rates[i].close,
                       (int)MathMax(rates[i].tick_volume, rates[i].real_volume)));
      written++;
     }
   FileClose(fh);

   PrintFormat("نوشته شد: %s · %d بار M1 (از %s تا %s)", name, written,
               TimeToString(rates[0].time, TIME_DATE),
               TimeToString(rates[n - 1].time, TIME_DATE));
   Print("روی لینوکس: ./scripts/fetch-history.sh");
  }
//+------------------------------------------------------------------+
