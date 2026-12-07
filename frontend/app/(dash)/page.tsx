"use client";

import Link from "next/link";
import { useState } from "react";
import { post, usePoll } from "@/lib/api";
import { ago, money, pct, plClass } from "@/lib/format";
import type { Overview } from "@/lib/types";
import { EquityChart } from "@/components/equity-chart";
import { OpenPositionsTable } from "@/components/positions-table";
import { SignalsTable } from "@/components/signals-list";
import { Card, ErrorBanner, Stat, SummaryTable } from "@/components/ui";
import { useViewer } from "@/lib/role";

type EquityPoint = { at: number; balance: number; equity: number };

export default function OverviewPage() {
  const { data: o, error, refresh } = usePoll<Overview>("overview", 15_000);
  const equity = usePoll<{ points: EquityPoint[] }>("equity?days=30", 300_000);
  const currency = o?.account.currency ?? "USD";
  const lossUsed = o ? Math.min(100, (o.daily.loss_used_percent / o.daily.loss_limit_percent) * 100) : 0;

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-end justify-between gap-2">
        <div>
          <h1 className="text-2xl font-semibold text-slate-900">Overview</h1>
          <p className="text-sm text-slate-500">
            Live account data from MT5 · updated {o ? ago(o.account.snapshot_at) : "…"}
          </p>
        </div>
      </div>
      <ErrorBanner message={error} />

      <div className="grid grid-cols-2 gap-3 lg:grid-cols-5">
        {o?.account.capital_start ? (
          <Stat label="Bot capital" value={money(o.account.capital, currency)}
            hint={`started at ${money(o.account.capital_start, currency)} · demo holds ${money(o.account.equity, currency)}`} />
        ) : (
          <Stat label="Balance" value={money(o?.account.balance, currency)} />
        )}
        <Stat label="Equity" value={money(o?.account.equity, currency)} />
        <Stat label="Floating P/L" value={money(o?.account.floating, currency, true)} tone={plClass(o?.account.floating)} />
        <Stat label="Today P/L" value={money(o?.daily.today_pl, currency, true)} tone={plClass(o?.daily.today_pl)}
          hint={o ? `from ${money(o.daily.starting_equity, currency)} at 00:00 UTC` : undefined} />
        <Stat label="Open trades" value={o ? `${o.positions.length} / ${o.limits.max_open_positions}` : "—"}
          hint={o ? `Free margin ${money(o.account.margin_free, currency)}` : undefined} />
      </div>

      <div className="grid gap-6 lg:grid-cols-3">
        <Card title="Equity curve (30 days)" className="lg:col-span-2">
          <EquityChart points={equity.data?.points ?? []} />
        </Card>
        <Card title="Today's risk">
          <div className="space-y-5">
            <div>
              <div className="flex justify-between text-sm">
                <span className="text-slate-600">Daily loss limit</span>
                <span className="num font-medium">
                  {o ? `${o.daily.loss_used_percent.toFixed(2)}% of ${o.daily.loss_limit_percent}%` : "—"}
                </span>
              </div>
              <div className="mt-2 h-2 rounded-full bg-slate-100">
                <div
                  className={`h-2 rounded-full ${lossUsed > 75 ? "bg-rose-500" : lossUsed > 40 ? "bg-amber-500" : "bg-emerald-500"}`}
                  style={{ width: `${lossUsed}%` }}
                />
              </div>
              {o?.daily.paused_by_loss && <p className="mt-2 text-xs text-rose-600">Limit reached: entries paused until tomorrow.</p>}
            </div>
            <div className="flex justify-between text-sm">
              <span className="text-slate-600">Entries today</span>
              <span className="num font-medium">{o ? `${o.daily.entries} / ${o.daily.max_entries}` : "—"}</span>
            </div>
            <div>
              <div className="flex items-center justify-between text-sm">
                <span className="text-slate-600">Risk per trade</span>
                <span className="flex items-center gap-2">
                  <span className="num font-medium">
                    {o ? (o.limits.strict_risk ? `${o.limits.max_risk_percent}% max` : "min lot always") : "—"}
                  </span>
                  {o && (
                    <RiskLock on={o.limits.strict_risk} path="risk/strict" onChanged={refresh}
                      title={o.limits.strict_risk ? `${o.limits.max_risk_percent}% lock ON - click to allow bigger minimum-lot trades` : `${o.limits.max_risk_percent}% lock OFF - click to turn it back on`} />
                  )}
                </span>
              </div>
              {o && !o.limits.strict_risk && (
                <p className="mt-1 text-xs text-amber-600">
                  1% lock off: gold/silver trades are taken at the minimum lot even if they risk more than {o.limits.max_risk_percent}%.
                </p>
              )}
            </div>
            <div>
              <div className="flex items-center justify-between text-sm">
                <span className="text-slate-600">Portfolio risk (all open trades)</span>
                <span className="flex items-center gap-2">
                  <span className="num font-medium">
                    {o ? (o.limits.portfolio_risk ? `${o.limits.max_total_risk_percent}% max` : "no limit") : "—"}
                  </span>
                  {o && (
                    <RiskLock on={o.limits.portfolio_risk} path="risk/portfolio" onChanged={refresh}
                      title={o.limits.portfolio_risk ? "Portfolio lock ON - click so every strategy can take its signal" : "Portfolio lock OFF - click to turn it back on"} />
                  )}
                </span>
              </div>
              {o && !o.limits.portfolio_risk && (
                <p className="mt-1 text-xs text-amber-600">
                  Portfolio lock off: every strategy takes its own signal, even when open trades already risk more than {o.limits.max_total_risk_percent}% together. Max open trades and the daily loss limit still apply.
                </p>
              )}
            </div>
            <div className="flex justify-between text-sm">
              <span className="text-slate-600">Closed bot trades</span>
              <span className="num font-medium">
                {o ? `${o.summary.wins}W / ${o.summary.losses}L · ${pct(o.summary.win_rate)}` : "—"}
              </span>
            </div>
          </div>
        </Card>
      </div>

      <Card title="Open positions" action={<Link href="/positions" className="text-sm text-indigo-600 hover:underline">All positions →</Link>}>
        <OpenPositionsTable positions={o?.positions ?? []} onChanged={refresh} />
      </Card>

      <Card title="Bot trade results (closed)">
        <SummaryTable rows={[{ label: "All strategies", s: o?.summary ?? null }]} />
      </Card>

      <Card title="Latest signals" action={<Link href="/signals" className="text-sm text-indigo-600 hover:underline">All signals →</Link>}>
        <SignalsTable signals={o?.signals ?? []} />
      </Card>
    </div>
  );
}

/** On/off switch for a risk lock (1% per-trade lock, portfolio lock). Admin only. */
function RiskLock({ on, path, title, onChanged }: { on: boolean; path: string; title: string; onChanged: () => void }) {
  const [busy, setBusy] = useState(false);
  const viewer = useViewer();
  const [error, setError] = useState<string | null>(null);
  async function flip() {
    setBusy(true);
    setError(null);
    try {
      await post(`${path}/${on ? "off" : "on"}`, {});
      onChanged();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed");
    } finally {
      setBusy(false);
    }
  }
  return (
    <>
    {error && <span className="text-xs text-rose-600">{error}</span>}
    <button type="button" role="switch" aria-checked={on} disabled={busy || viewer} onClick={flip}
      title={title}
      className={`relative inline-flex h-5 w-9 shrink-0 items-center rounded-full transition-colors disabled:opacity-50 ${on ? "bg-emerald-500" : "bg-slate-300"}`}>
      <span className={`inline-block h-4 w-4 rounded-full bg-white shadow transition-transform ${on ? "translate-x-4" : "translate-x-0.5"}`} />
    </button>
    </>
  );
}
