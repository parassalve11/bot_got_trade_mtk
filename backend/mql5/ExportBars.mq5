//+------------------------------------------------------------------+
//| ExportBars.mq5 - script: writes M5, M15 and H1 candles of InpSymbol (server time, OHLC,
//| tick volume) to Common\Files\bars_<symbol>_<tf>.csv, for checking the bot's Python strategy
//| code against the Strategy Tester bar by bar. With InpClose the terminal closes when done.
//+------------------------------------------------------------------+
#property script_show_inputs
#property copyright "BYTEFX"
#property version   "1.00"

input string   InpSymbol = "XAUUSD";
input datetime InpFrom   = D'2025.06.01';
input datetime InpTo     = D'2026.12.01';
input bool     InpClose  = true;

void Dump(ENUM_TIMEFRAMES tf, string name)
{
   MqlRates r[];
   int n = 0;
   for(int attempt = 0; attempt < 60 && n <= 0; attempt++)
   {
      n = CopyRates(InpSymbol, tf, InpFrom, InpTo, r);
      if(n <= 0) Sleep(1000);
   }
   int fh = FileOpen(StringFormat("bars_%s_%s.csv", InpSymbol, name), FILE_WRITE | FILE_CSV | FILE_COMMON | FILE_ANSI, ',');
   if(fh == INVALID_HANDLE) return;
   FileWrite(fh, "time", "open", "high", "low", "close", "volume");
   for(int i = 0; i < n; i++)
      FileWrite(fh, (long)r[i].time, DoubleToString(r[i].open, 5), DoubleToString(r[i].high, 5),
                DoubleToString(r[i].low, 5), DoubleToString(r[i].close, 5), (long)r[i].tick_volume);
   FileClose(fh);
   PrintFormat("ExportBars: %s %s %d candles", InpSymbol, name, n);
}

void OnStart()
{
   SymbolSelect(InpSymbol, true);
   Dump(PERIOD_M5, "M5");
   Dump(PERIOD_M15, "M15");
   Dump(PERIOD_H1, "H1");
   if(InpClose) TerminalClose(0);
}
