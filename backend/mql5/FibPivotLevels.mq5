//+------------------------------------------------------------------+
//| FibPivotLevels.mq5 - gold "BUY above / SELL below" Fibonacci pivot levels
//| (research/gold_levels.py "classic kind=fib entry=r1").
//| Levels from the previous server day: P = (H+L+C)/3, range = H-L,
//| BUY above R1 = P+0.382 range, T1 = R2 = P+0.618 range, T2 = R3 = P+range, stop = P.
//| SELL below S1 = P-0.382 range, T1 = S2, T2 = S3, stop = P.
//| First M15 close that crosses a trigger (from StartHour to 20:00) -> market entry with two
//| half positions: one takes profit at T1, one at T2. After T1 the runner's stop moves to entry.
//| One trade per day, flat at ExitHour. Orders only in the Strategy Tester unless allowed.
//+------------------------------------------------------------------+
#property copyright   "BYTEFX"
#property version     "1.00"
#property description "Gold Fibonacci pivot BUY above / SELL below levels, T1/T2, for the Strategy Tester."
#include <Trade/Trade.mqh>

input int    InpStartHour = 0;      // First entry hour (server)
input int    InpLastHour  = 20;     // No new entries from this hour
input int    InpExitHour  = 23;     // Close everything at this hour
input int    InpDir       = 0;      // 0 both, 1 BUY only, -1 SELL only
input double InpRiskPct   = 1.0;    // Risk per trade, both halves together (% of balance)
input int    InpOnly      = 0;      // 0 both halves (T1 + T2, runner to entry), 1 T1 only, 2 T2 only (as the bot's split streams)
input ulong  InpMagic     = 720040;
input bool   InpAllowLive = false;  // Allow live trading (keep OFF)

CTrade trade;
datetime lastBar = 0;
long     doneDay = -1;
ulong    p1 = 0, p2 = 0;           // T1 half, T2 half (position ids)
int      dir = 0;
double   entryPx = 0, riskMoney = 0;
datetime entryT = 0;
bool     t1Hit = false, beDone = false;
int      stN[2], stW[2], stT1[2], stT2[2];
double   stR[2], stM[2];
int      csvH = INVALID_HANDLE;

int OnInit()
{
   trade.SetExpertMagicNumber(InpMagic);
   trade.SetTypeFillingBySymbol(_Symbol);
   trade.SetDeviationInPoints(100);
   ArrayInitialize(stN, 0); ArrayInitialize(stW, 0); ArrayInitialize(stT1, 0); ArrayInitialize(stT2, 0);
   ArrayInitialize(stR, 0); ArrayInitialize(stM, 0);
   csvH = FileOpen(StringFormat("FP_%s_%d_trades.csv", _Symbol, InpOnly), FILE_WRITE | FILE_CSV | FILE_COMMON | FILE_ANSI, ',');
   if(csvH != INVALID_HANDLE) FileWrite(csvH, "entry_time", "exit_time", "side", "profit", "R", "t1", "t2");
   return INIT_SUCCEEDED;
}

double PosMoney(ulong id, bool &tpHit)
{
   double m = 0; tpHit = false;
   if(id == 0 || !HistorySelectByPosition(id)) return 0;
   for(int i = 0; i < HistoryDealsTotal(); i++)
   {
      ulong d = HistoryDealGetTicket(i);
      m += HistoryDealGetDouble(d, DEAL_PROFIT) + HistoryDealGetDouble(d, DEAL_COMMISSION) + HistoryDealGetDouble(d, DEAL_SWAP);
      if(HistoryDealGetInteger(d, DEAL_ENTRY) == DEAL_ENTRY_OUT && HistoryDealGetInteger(d, DEAL_REASON) == DEAL_REASON_TP) tpHit = true;
   }
   return m;
}

bool Open(ulong id) { return id != 0 && PositionSelectByTicket(id); }

void Book()
{
   bool h1, h2;
   double money = PosMoney(p1, h1) + PosMoney(p2, h2);
   int s = dir == 1 ? 0 : 1;
   double r = money / MathMax(riskMoney, 1e-9);
   stN[s]++; stR[s] += r; stM[s] += money;
   if(money > 0) stW[s]++;
   if(h1) stT1[s]++;
   if(h2) stT2[s]++;
   if(csvH != INVALID_HANDLE)
      FileWrite(csvH, TimeToString(entryT, TIME_DATE | TIME_MINUTES), TimeToString(TimeCurrent(), TIME_DATE | TIME_MINUTES),
                dir == 1 ? "BUY" : "SELL", DoubleToString(money, 2), DoubleToString(r, 3), h1 ? 1 : 0, h2 ? 1 : 0);
   p1 = p2 = 0; dir = 0; t1Hit = false; beDone = false;
}

void OnTick()
{
   if(!(MQLInfoInteger(MQL_TESTER) || InpAllowLive)) return;
   datetime tnow = TimeCurrent();
   datetime exitAt = (datetime)((long)tnow / 86400 * 86400 + InpExitHour * 3600 - 300);
   if(dir != 0)
   {
      bool o1 = Open(p1), o2 = Open(p2);
      // T1 half gone (target) -> runner stop to entry
      if(!o1 && o2 && !beDone)
      {
         bool h; PosMoney(p1, h);
         if(h && PositionSelectByTicket(p2))
         {
            double tp = PositionGetDouble(POSITION_TP);
            if(trade.PositionModify(p2, entryPx, tp)) beDone = true;
         }
         else beDone = true;
      }
      if((o1 || o2) && (tnow >= exitAt || (long)entryT / 86400 != (long)tnow / 86400))
      {
         if(o1) trade.PositionClose(p1);
         if(o2) trade.PositionClose(p2);
         o1 = Open(p1); o2 = Open(p2);
      }
      if(!o1 && !o2) Book();
   }
   datetime cur = iTime(_Symbol, PERIOD_M15, 0);
   if(cur == lastBar) return;
   lastBar = cur;
   long today = (long)cur / 86400;
   if(dir != 0 || doneDay == today) return;

   // the M15 candle that just closed, and the one before it
   MqlRates r[];
   ArraySetAsSeries(r, true);
   if(CopyRates(_Symbol, PERIOD_M15, 1, 2, r) < 2) return;
   MqlDateTime b; TimeToStruct(r[0].time, b);
   if((long)r[0].time / 86400 != today || b.hour < InpStartHour || b.hour >= InpLastHour || tnow >= exitAt) return;
   bool firstOfDay = (long)r[1].time / 86400 != today;

   // previous server day (D1 bar 1)
   double h = iHigh(_Symbol, PERIOD_D1, 1), l = iLow(_Symbol, PERIOD_D1, 1), c = iClose(_Symbol, PERIOD_D1, 1);
   if(h <= 0 || l <= 0 || (long)iTime(_Symbol, PERIOD_D1, 0) / 86400 != today) return;
   double pp = (h + l + c) / 3, rg = h - l;
   double r1 = pp + 0.382 * rg, r2 = pp + 0.618 * rg, r3 = pp + rg;
   double s1 = pp - 0.382 * rg, s2 = pp - 0.618 * rg, s3 = pp - rg;

   int d = 0; double t1 = 0, t2 = 0;
   if(InpDir >= 0 && r[0].close > r1 && (firstOfDay || r[1].close <= r1)) { d = 1; t1 = r2; t2 = r3; }
   else if(InpDir <= 0 && r[0].close < s1 && (firstOfDay || r[1].close >= s1)) { d = -1; t1 = s2; t2 = s3; }
   if(d == 0) return;
   doneDay = today;

   double px = d == 1 ? SymbolInfoDouble(_Symbol, SYMBOL_ASK) : SymbolInfoDouble(_Symbol, SYMBOL_BID);
   double tick = SymbolInfoDouble(_Symbol, SYMBOL_TRADE_TICK_SIZE); if(tick <= 0) tick = _Point;
   double sl = MathRound(pp / tick) * tick;
   t1 = MathRound(t1 / tick) * tick; t2 = MathRound(t2 / tick) * tick;
   if(d * (px - sl) <= 0 || d * ((InpOnly == 2 ? t2 : t1) - px) <= 0) return;
   ENUM_ORDER_TYPE ot = d == 1 ? ORDER_TYPE_BUY : ORDER_TYPE_SELL;
   double loss = 0;
   if(!OrderCalcProfit(ot, _Symbol, 1.0, px, sl, loss) || loss >= 0) return;
   double step = SymbolInfoDouble(_Symbol, SYMBOL_VOLUME_STEP), mn = SymbolInfoDouble(_Symbol, SYMBOL_VOLUME_MIN);
   double half = MathMax(mn, MathFloor(AccountInfoDouble(ACCOUNT_BALANCE) * InpRiskPct / 100.0 / -loss / (InpOnly ? 1 : 2) / step) * step);

   ulong ids[2] = {0, 0};
   double tps[2]; tps[0] = t1; tps[1] = t2;
   for(int k = 0; k < 2; k++)
   {
      if((InpOnly == 1 && k == 1) || (InpOnly == 2 && k == 0)) continue;
      bool ok = d == 1 ? trade.Buy(half, _Symbol, 0, sl, tps[k], "FP") : trade.Sell(half, _Symbol, 0, sl, tps[k], "FP");
      if(ok && trade.ResultRetcode() == TRADE_RETCODE_DONE && HistoryDealSelect(trade.ResultDeal()))
         ids[k] = (ulong)HistoryDealGetInteger(trade.ResultDeal(), DEAL_POSITION_ID);
   }
   if(ids[0] == 0 && ids[1] == 0) return;
   p1 = ids[0]; p2 = ids[1]; dir = d; entryT = TimeCurrent(); beDone = false;
   entryPx = PositionSelectByTicket(p1 ? p1 : p2) ? PositionGetDouble(POSITION_PRICE_OPEN) : px;
   double l2 = 0;
   if(OrderCalcProfit(ot, _Symbol, half * ((p1 ? 1 : 0) + (p2 ? 1 : 0)), entryPx, sl, l2)) riskMoney = -l2;
}

double OnTester() { return stR[0] + stR[1]; }

void OnDeinit(const int reason)
{
   if(dir != 0)
   {
      if(Open(p1)) trade.PositionClose(p1);
      if(Open(p2)) trade.PositionClose(p2);
      Book();
   }
   int n = stN[0] + stN[1];
   string s = StringFormat("%s FibPivotLevels | trades %d win %.1f%% T1 %.1f%% T2 %.1f%% netR %+.1f money %+.2f | BUY %d %+.1fR | SELL %d %+.1fR",
      _Symbol, n, n ? 100.0 * (stW[0] + stW[1]) / n : 0, n ? 100.0 * (stT1[0] + stT1[1]) / n : 0,
      n ? 100.0 * (stT2[0] + stT2[1]) / n : 0, stR[0] + stR[1], stM[0] + stM[1], stN[0], stR[0], stN[1], stR[1]);
   Print(s);
   int fh = FileOpen(StringFormat("FP_%s_%d_summary.txt", _Symbol, InpOnly), FILE_WRITE | FILE_TXT | FILE_COMMON | FILE_ANSI);
   if(fh != INVALID_HANDLE) { FileWriteString(fh, s + "\n"); FileClose(fh); }
   if(csvH != INVALID_HANDLE) FileClose(csvH);
}
