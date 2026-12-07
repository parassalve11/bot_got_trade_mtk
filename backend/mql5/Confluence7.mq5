//+------------------------------------------------------------------+
//| Confluence7.mq5 - "all conditions must agree" trend-pullback strategy, max 2 trades a day.
//| Run on M5 (filters M15 + H1) or M15 (filters H1 + H4). BUY needs ALL of (SELL = mirror):
//|  C1 higher TF : close > EMA200 and EMA50 > EMA200            (big trend up)
//|  C2 middle TF : EMA20 > EMA50                                 (medium trend up)
//|  C3 VWAP      : close above the day VWAP                      (buyers in control today)
//|  C4 ADX       : ADX(14) >= InpAdxMin and +DI > -DI            (trend has strength)
//|  C5 pullback  : RSI(14) dipped below InpRsiDip in the last 6 bars (bought a dip, not a top)
//|  C6 momentum  : RSI(14) crosses back above 50 on the closed bar
//|  C7 candle    : closed bar is bullish and closes above the previous bar's high
//|  C8 session   : InpFrom..InpTo server time (London + New York), max InpMaxDay trades a day
//| Stop: lowest low of the last 6 bars - 0.1 ATR (kept within 0.7..3 ATR). Target InpTargetR x risk.
//| Max hold InpHoldMins. InpUseC1=0 drops C1 (looser variant). Orders only in the Strategy Tester.
//+------------------------------------------------------------------+
#property copyright   "BYTEFX"
#property version     "1.00"
#property description "7-condition confluence trend pullback, max 2 trades a day, Strategy Tester."
#include <Trade/Trade.mqh>

input double InpTargetR  = 1.0;   // exit mode 0 target (R)
input int    InpExitMode = 0;     // 0 fixed target, 1 ATR trailing stop (no target), 2 half at 1R + trail rest
input double InpTrailAtr = 2.5;   // trailing distance (x ATR14) for modes 1 and 2
input int    InpUseC1    = 1;      // 1 = require the higher-TF trend (C1)
input double InpAdxMin   = 20;
input double InpRsiDip   = 40;     // BUY: RSI must have dipped below this (SELL: above 100 - this)
input int    InpHoldMins = 240;
input int    InpFrom     = 1000;
input int    InpTo       = 2000;
input int    InpMaxDay   = 2;
input int    InpDir      = 0;
input double InpRiskPct  = 1.0;
input string InpTag      = "c7";
input ulong  InpMagic    = 720090;
input bool   InpAllowLive = false;

CTrade trade;
ENUM_TIMEFRAMES tf, midTf, hiTf;
int hE200, hE50h, hE20m, hE50m, hAdx, hRsi, hAtr;
datetime lastBar = 0;
long curDay = -1; int dayTrades = 0; double cumPV = 0, cumV = 0;
ulong pos = 0; int dir = 0; double riskMoney = 0; datetime entryT = 0;
double entryPx = 0, riskPx = 0, curSl = 0, best = 0; bool halfDone = false;
int stN[2], stW[2]; double stR[2], stM[2], gW = 0, gL = 0, cumR = 0, peakR = 0, maxDD = 0;
int csvH = INVALID_HANDLE;

int OnInit()
{
   trade.SetExpertMagicNumber(InpMagic);
   trade.SetTypeFillingBySymbol(_Symbol);
   trade.SetDeviationInPoints(100);
   tf = (ENUM_TIMEFRAMES)_Period;
   if(tf == PERIOD_M5) { midTf = PERIOD_M15; hiTf = PERIOD_H1; }
   else                { midTf = PERIOD_H1;  hiTf = PERIOD_H4; }
   hE200 = iMA(_Symbol, hiTf, 200, 0, MODE_EMA, PRICE_CLOSE);
   hE50h = iMA(_Symbol, hiTf, 50, 0, MODE_EMA, PRICE_CLOSE);
   hE20m = iMA(_Symbol, midTf, 20, 0, MODE_EMA, PRICE_CLOSE);
   hE50m = iMA(_Symbol, midTf, 50, 0, MODE_EMA, PRICE_CLOSE);
   hAdx  = iADX(_Symbol, tf, 14);
   hRsi  = iRSI(_Symbol, tf, 14, PRICE_CLOSE);
   hAtr  = iATR(_Symbol, tf, 14);
   ArrayInitialize(stN, 0); ArrayInitialize(stW, 0); ArrayInitialize(stR, 0); ArrayInitialize(stM, 0);
   csvH = FileOpen(StringFormat("C7_%s_trades.csv", InpTag), FILE_WRITE | FILE_CSV | FILE_COMMON | FILE_ANSI, ',');
   if(csvH != INVALID_HANDLE) FileWrite(csvH, "entry_time", "exit_time", "side", "profit", "R", "tp");
   return INIT_SUCCEEDED;
}

double B(int h, int buf, int shift) { double a[]; return CopyBuffer(h, buf, shift, 1, a) == 1 ? a[0] : EMPTY_VALUE; }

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

void Book()
{
   bool tp; double money = PosMoney(pos, tp);
   int s = dir == 1 ? 0 : 1;
   double r = money / MathMax(riskMoney, 1e-9);
   stN[s]++; stR[s] += r; stM[s] += money;
   if(money > 0) { stW[s]++; gW += r; } else gL -= r;
   cumR += r; peakR = MathMax(peakR, cumR); maxDD = MathMax(maxDD, peakR - cumR);
   if(csvH != INVALID_HANDLE)
      FileWrite(csvH, TimeToString(entryT, TIME_DATE | TIME_MINUTES), TimeToString(TimeCurrent(), TIME_DATE | TIME_MINUTES),
                dir == 1 ? "BUY" : "SELL", DoubleToString(money, 2), DoubleToString(r, 3), tp ? 1 : 0);
   pos = 0; dir = 0;
}

void OnTick()
{
   if(!(MQLInfoInteger(MQL_TESTER) || InpAllowLive)) return;
   datetime tnow = TimeCurrent();
   if(dir != 0)
   {
      bool open = PositionSelectByTicket(pos);
      // exit mode 2: half off at +1R, stop to entry, rest trails
      if(open && InpExitMode == 2 && !halfDone)
      {
         double bid = SymbolInfoDouble(_Symbol, SYMBOL_BID), ask = SymbolInfoDouble(_Symbol, SYMBOL_ASK);
         double now = dir == 1 ? bid : ask;
         if(dir * (now - entryPx) >= riskPx)
         {
            double vol = PositionGetDouble(POSITION_VOLUME);
            double step = SymbolInfoDouble(_Symbol, SYMBOL_VOLUME_STEP);
            double half = MathFloor(vol / 2 / step) * step;
            if(half >= SymbolInfoDouble(_Symbol, SYMBOL_VOLUME_MIN)) trade.PositionClosePartial(pos, half);
            if(PositionSelectByTicket(pos)) { trade.PositionModify(pos, entryPx, 0); curSl = entryPx; }
            halfDone = true;
            open = PositionSelectByTicket(pos);
         }
      }
      if(open && (tnow >= entryT + InpHoldMins * 60 || (long)tnow % 86400 >= 23 * 3600 - 300))
      { trade.PositionClose(pos); open = PositionSelectByTicket(pos); }
      if(!open) Book();
   }
   datetime cur = iTime(_Symbol, tf, 0);
   if(cur == lastBar) return;
   lastBar = cur;
   // exit modes 1 and 2: ATR trailing stop from the best close since entry, moved on each closed bar
   if(dir != 0 && InpExitMode >= 1 && PositionSelectByTicket(pos))
   {
      double c1 = iClose(_Symbol, tf, 1), atr1 = B(hAtr, 0, 1);
      if(atr1 != EMPTY_VALUE && atr1 > 0)
      {
         best = dir == 1 ? MathMax(best, c1) : MathMin(best, c1);
         double tick = SymbolInfoDouble(_Symbol, SYMBOL_TRADE_TICK_SIZE); if(tick <= 0) tick = _Point;
         double ns = MathRound((best - dir * InpTrailAtr * atr1) / tick) * tick;
         double px = dir == 1 ? SymbolInfoDouble(_Symbol, SYMBOL_BID) : SymbolInfoDouble(_Symbol, SYMBOL_ASK);
         if(dir * (ns - curSl) > 0 && dir * (px - ns) > 0 && trade.PositionModify(pos, ns, 0)) curSl = ns;
      }
   }

   MqlRates r[];
   ArraySetAsSeries(r, true);
   if(CopyRates(_Symbol, tf, 1, 7, r) < 7) return;
   long d0 = (long)r[0].time / 86400;
   if(d0 != curDay) { curDay = d0; cumPV = 0; cumV = 0; dayTrades = 0; }
   double v = (double)MathMax(r[0].tick_volume, 1);
   cumPV += (r[0].high + r[0].low + r[0].close) / 3 * v; cumV += v;
   double vwap = cumPV / cumV;

   if(dir != 0 || dayTrades >= InpMaxDay) return;
   int m = (int)(((long)cur % 86400) / 60);
   int from = (InpFrom / 100) * 60 + InpFrom % 100, to = (InpTo / 100) * 60 + InpTo % 100;
   if(m < from || m > to) return;                                           // C8

   double e200 = B(hE200, 0, 1), e50h = B(hE50h, 0, 1), e20m = B(hE20m, 0, 1), e50m = B(hE50m, 0, 1);
   double adx = B(hAdx, 0, 1), pdi = B(hAdx, 1, 1), mdi = B(hAdx, 2, 1), atr = B(hAtr, 0, 1);
   double rsi[]; ArraySetAsSeries(rsi, true);
   if(CopyBuffer(hRsi, 0, 1, 7, rsi) < 7) return;
   if(e200 == EMPTY_VALUE || e50h == EMPTY_VALUE || e20m == EMPTY_VALUE || e50m == EMPTY_VALUE ||
      adx == EMPTY_VALUE || atr == EMPTY_VALUE || atr <= 0) return;
   double hc = iClose(_Symbol, hiTf, 1);
   double rmin = rsi[1], rmax = rsi[1];
   for(int i = 1; i < 7; i++) { rmin = MathMin(rmin, rsi[i]); rmax = MathMax(rmax, rsi[i]); }

   int d = 0;
   bool buy = (InpUseC1 == 0 || (hc > e200 && e50h > e200))                 // C1
           && e20m > e50m                                                   // C2
           && r[0].close > vwap                                             // C3
           && adx >= InpAdxMin && pdi > mdi                                 // C4
           && rmin < InpRsiDip                                              // C5
           && rsi[1] <= 50 && rsi[0] > 50                                   // C6
           && r[0].close > r[0].open && r[0].close > r[1].high;             // C7
   bool sell = (InpUseC1 == 0 || (hc < e200 && e50h < e200))
           && e20m < e50m
           && r[0].close < vwap
           && adx >= InpAdxMin && mdi > pdi
           && rmax > 100 - InpRsiDip
           && rsi[1] >= 50 && rsi[0] < 50
           && r[0].close < r[0].open && r[0].close < r[1].low;
   if(buy && InpDir >= 0) d = 1; else if(sell && InpDir <= 0) d = -1;
   if(d == 0) return;

   double px = d == 1 ? SymbolInfoDouble(_Symbol, SYMBOL_ASK) : SymbolInfoDouble(_Symbol, SYMBOL_BID);
   double tick = SymbolInfoDouble(_Symbol, SYMBOL_TRADE_TICK_SIZE); if(tick <= 0) tick = _Point;
   double ext = r[0].low, exh = r[0].high;
   for(int i = 1; i < 6; i++) { ext = MathMin(ext, r[i].low); exh = MathMax(exh, r[i].high); }
   double risk = d == 1 ? px - (ext - 0.1 * atr) : (exh + 0.1 * atr) - px;
   risk = MathMin(MathMax(risk, 0.7 * atr), 3.0 * atr);
   double sl = MathRound((px - d * risk) / tick) * tick;
   double tp = InpExitMode == 0 ? MathRound((px + d * InpTargetR * risk) / tick) * tick : 0;
   ENUM_ORDER_TYPE ot = d == 1 ? ORDER_TYPE_BUY : ORDER_TYPE_SELL;
   double loss = 0;
   if(!OrderCalcProfit(ot, _Symbol, 1.0, px, sl, loss) || loss >= 0) return;
   double step = SymbolInfoDouble(_Symbol, SYMBOL_VOLUME_STEP), mn = SymbolInfoDouble(_Symbol, SYMBOL_VOLUME_MIN);
   double lots = MathMax(mn, MathFloor(AccountInfoDouble(ACCOUNT_BALANCE) * InpRiskPct / 100.0 / -loss / step) * step);
   bool ok = d == 1 ? trade.Buy(lots, _Symbol, 0, sl, tp, "C7") : trade.Sell(lots, _Symbol, 0, sl, tp, "C7");
   if(!ok || trade.ResultRetcode() != TRADE_RETCODE_DONE || !HistoryDealSelect(trade.ResultDeal())) return;
   pos = (ulong)HistoryDealGetInteger(trade.ResultDeal(), DEAL_POSITION_ID);
   dir = d; entryT = TimeCurrent(); dayTrades++;
   double fill = PositionSelectByTicket(pos) ? PositionGetDouble(POSITION_PRICE_OPEN) : px, l2 = 0;
   entryPx = fill; riskPx = d * (fill - sl); curSl = sl; best = r[0].close; halfDone = false;
   riskMoney = OrderCalcProfit(ot, _Symbol, lots, fill, sl, l2) ? -l2 : -loss * lots;
}

double OnTester() { return stR[0] + stR[1]; }

void OnDeinit(const int reason)
{
   if(dir != 0) { if(PositionSelectByTicket(pos)) trade.PositionClose(pos); Book(); }
   if(csvH != INVALID_HANDLE) FileClose(csvH);
   int n = stN[0] + stN[1];
   string s = StringFormat("%s %s | trades %d win %.1f%% netR %+.1f PF %.2f maxDD %.1fR money %+.2f | BUY %d %+.1fR | SELL %d %+.1fR",
      InpTag, _Symbol, n, n ? 100.0 * (stW[0] + stW[1]) / n : 0, stR[0] + stR[1], gL > 0 ? gW / gL : 0, maxDD,
      stM[0] + stM[1], stN[0], stR[0], stN[1], stR[1]);
   Print(s);
   int fh = FileOpen(StringFormat("C7_%s_summary.txt", InpTag), FILE_WRITE | FILE_TXT | FILE_COMMON | FILE_ANSI);
   if(fh != INVALID_HANDLE) { FileWriteString(fh, s + "\n"); FileClose(fh); }
}
