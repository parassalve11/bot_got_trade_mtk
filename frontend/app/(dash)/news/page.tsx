"use client";

import { useEffect, useState } from "react";
import { Bell, BellOff, ExternalLink, Save } from "lucide-react";
import { post, usePoll } from "@/lib/api";
import { ago, dateTime, money } from "@/lib/format";
import { blocks, clock, countdown, dayKey, dayLabel, phase, PROTECT_TEXT, symbolsFor } from "@/lib/news";
import type { Impact, NewsAction, NewsData, NewsEvent, NewsSettings } from "@/lib/types";
import { Badge, Button, Card, Empty, ErrorBanner, Table, Td, type Tone } from "@/components/ui";
import { useNow } from "@/components/news-banner";
import { useViewer } from "@/lib/role";

const IMPACT_TONE: Record<string, Tone> = { High: "red", Medium: "amber", Low: "gray" };
const IMPACTS: Impact[] = ["High", "Medium", "Low"];

function PhaseBadge({ data, e, now }: { data: NewsData; e: NewsEvent; now: number }) {
  if (!blocks(data, e)) return <span className="text-xs text-slate-400">Alert only</span>;
  if (!data.settings.enabled) return <Badge tone="gray">Filter off</Badge>;
  const p = phase(data, e, now);
  if (p === "done") return <span className="text-xs text-slate-400">Done</span>;
  if (p === "blocked") return <Badge tone="red">No new trades now</Badge>;
  if (p === "protect") return <Badge tone="red">Protecting trades</Badge>;
  return <Badge tone="amber">Blocks trades {clock(e.time - data.settings.block_before_min * 60)}–{clock(e.time + data.settings.block_after_min * 60)}</Badge>;
}

function AlertsButton() {
  const [permission, setPermission] = useState<string>("default");
  useEffect(() => {
    const t = setTimeout(() => setPermission("Notification" in window ? Notification.permission : "unsupported"), 0);
    return () => clearTimeout(t);
  }, []);
  if (permission === "unsupported" || (typeof window !== "undefined" && !window.isSecureContext)) {
    return (
      <span className="text-xs text-slate-500">
        Desktop alerts need https or localhost; the banner and sound still work here.
      </span>
    );
  }
  if (permission === "granted") return <Badge tone="green"><Bell size={12} /> Desktop alerts on</Badge>;
  if (permission === "denied") return <Badge tone="gray"><BellOff size={12} /> Alerts blocked in browser settings</Badge>;
  return (
    <Button variant="secondary" onClick={() => Notification.requestPermission().then(setPermission)}>
      <Bell size={16} /> Enable desktop alerts
    </Button>
  );
}

function SettingsCard({ data, onSaved }: { data: NewsData; onSaved: () => void }) {
  const viewer = useViewer();
  const [form, setForm] = useState<NewsSettings>(data.settings);
  const [message, setMessage] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const set = <K extends keyof NewsSettings>(k: K, v: NewsSettings[K]) => setForm((f) => ({ ...f, [k]: v }));
  const changed = JSON.stringify(form) !== JSON.stringify(data.settings);

  async function save() {
    setSaving(true);
    setMessage(null);
    try {
      await post("news/settings", form);
      setMessage("Saved. The bot uses the new settings within a second.");
      onSaved();
    } catch (err) {
      setMessage(err instanceof Error ? err.message : "Save failed");
    } finally {
      setSaving(false);
    }
  }

  const minutes = (k: "block_before_min" | "block_after_min" | "protect_min", label: string) => (
    <label className="flex items-center justify-between gap-3 text-sm">
      <span className="text-slate-600">{label}</span>
      <input type="number" min={k === "protect_min" ? 1 : 0} max={240} value={form[k]} disabled={viewer}
        onChange={(e) => set(k, Math.max(0, Math.min(240, Math.round(Number(e.target.value) || 0))))}
        className="num w-20 rounded-lg border border-slate-300 px-2 py-1 text-right disabled:bg-slate-50" />
    </label>
  );

  return (
    <Card title="News filter settings"
      action={!viewer && <Button onClick={save} disabled={!changed || saving}><Save size={16} /> Save</Button>}>
      <div className="space-y-3">
        <label className="flex items-center gap-2 text-sm font-medium text-slate-800">
          <input type="checkbox" checked={form.enabled} disabled={viewer} onChange={(e) => set("enabled", e.target.checked)} />
          News filter on (block new trades and protect open trades)
        </label>
        <div className="flex items-center gap-3 text-sm">
          <span className="text-slate-600">Acts on news with impact</span>
          {IMPACTS.map((i) => (
            <label key={i} className="flex items-center gap-1">
              <input type="checkbox" checked={form.impacts.includes(i)} disabled={viewer}
                onChange={(e) => set("impacts", e.target.checked ? [...form.impacts, i] : form.impacts.filter((x) => x !== i))} />
              <Badge tone={IMPACT_TONE[i]}>{i}</Badge>
            </label>
          ))}
        </div>
        {minutes("block_before_min", "No new trades from (minutes before release)")}
        {minutes("block_after_min", "…until (minutes after release)")}
        <label className="flex items-center justify-between gap-3 text-sm">
          <span className="text-slate-600">Open trades before the release</span>
          <select value={form.protect_mode} disabled={viewer}
            onChange={(e) => set("protect_mode", e.target.value as NewsSettings["protect_mode"])}
            className="rounded-lg border border-slate-300 px-2 py-1 disabled:bg-slate-50">
            <option value="profit">Close trades in profit (lock profit)</option>
            <option value="all">Close all trades</option>
            <option value="off">Do nothing (keep stop-loss)</option>
          </select>
        </label>
        {form.protect_mode !== "off" && minutes("protect_min", "Protect trades from (minutes before release)")}
        <p className="rounded-lg bg-slate-50 px-3 py-2 text-xs text-slate-600">
          {PROTECT_TEXT[form.protect_mode]}. Gold, silver and US stocks follow USD news; currency pairs follow both of
          their currencies. Alerts play for these news even when the filter is off.
        </p>
        {message && <p className="text-sm text-slate-700">{message}</p>}
      </div>
    </Card>
  );
}

function actionText(a: NewsAction): string {
  const d = a.details as Record<string, string | number | boolean>;
  switch (a.action) {
    case "news_entry_blocked":
      return `Skipped a new ${d.side === "LONG" ? "BUY" : "SELL"} on ${d.symbol} (${d.instance}) because of ${d.news}` +
        (d.closed_previous ? "; the old trade was closed" : "");
    case "news_protect_close":
      return `Closed ${d.symbol} ${d.side === "LONG" ? "BUY" : "SELL"} (${d.instance}) at ${money(Number(d.profit), "USD", true)} before ${d.news}`;
    case "news_protect_kept":
      return `Kept ${d.symbol} ${d.side === "LONG" ? "BUY" : "SELL"} (${d.instance}) at ${money(Number(d.profit), "USD", true)} before ${d.news}: in loss, its stop stays`;
    default:
      return "News filter settings changed";
  }
}

export default function NewsPage() {
  const { data, error, refresh } = usePoll<NewsData>("news", 60_000);
  const now = useNow();
  const [all, setAll] = useState(false);

  const events = (data?.calendar.events ?? []).filter((e) => all || e.time > now - 86400);
  const days: { key: string; label: string; rows: NewsEvent[] }[] = [];
  for (const e of events) {
    const key = dayKey(e.time);
    if (days.at(-1)?.key !== key) days.push({ key, label: dayLabel(e.time), rows: [] });
    days.at(-1)!.rows.push(e);
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="text-2xl font-semibold text-slate-900">News</h1>
          <p className="text-sm text-slate-500">
            Economic calendar for the currencies the bot trades, gold and silver headlines, and what the news filter did.
            Times are your local time.
          </p>
        </div>
        <div className="flex items-center gap-2">
          <Button variant="ghost" onClick={() => {
            const ctx = new AudioContext(); const o = ctx.createOscillator(); o.connect(ctx.destination);
            o.start(); o.stop(ctx.currentTime + 0.25);
          }}>Test sound</Button>
          <AlertsButton />
        </div>
      </div>
      <ErrorBanner message={error} />
      {data && now > 0 && (
        <div className="grid gap-6 lg:grid-cols-3">
          <div className="space-y-6 lg:col-span-2">
            <Card
              title={`Economic calendar · ${data.currencies.join(", ")}`}
              action={
                <span className="flex items-center gap-3 text-xs text-slate-500">
                  <label className="flex items-center gap-1">
                    <input type="checkbox" checked={all} onChange={(e) => setAll(e.target.checked)} /> Show past days
                  </label>
                  Updated {ago(data.calendar.fetched_at)}
                </span>
              }
            >
              {data.calendar.error && (
                <p className="mb-3 rounded-lg bg-amber-50 px-3 py-2 text-xs text-amber-800">
                  Last calendar download failed ({data.calendar.error}); showing the last good copy.
                  {!data.calendar.fetched_at && " Without a calendar the news filter cannot block anything."}
                </p>
              )}
              {!days.length ? (
                <Empty>No high or medium impact news left this week. The new week appears on Sunday.</Empty>
              ) : (
                <Table head={["Time", "", "Impact", "Event", "Forecast", "Previous", "Affects", "Bot"]}>
                  {days.map((d) => [
                    <tr key={d.key} className="bg-slate-50">
                      <td colSpan={8} className="px-4 py-1.5 text-xs font-semibold uppercase tracking-wide text-slate-600">{d.label}</td>
                    </tr>,
                    ...d.rows.map((e) => {
                      const soon = e.time > now && e.time - now < 6 * 3600;
                      return (
                        <tr key={`${e.time}${e.country}${e.title}`} className={phase(data, e, now) === "done" ? "opacity-50" : ""}>
                          <Td className="num">
                            {clock(e.time)}
                            {soon && <span className="ml-1 text-xs text-slate-500">in {countdown(e.time - now)}</span>}
                          </Td>
                          <Td className="font-medium">{e.country}</Td>
                          <Td><Badge tone={IMPACT_TONE[e.impact] ?? "gray"}>{e.impact}</Badge></Td>
                          <Td className="whitespace-normal">{e.title}</Td>
                          <Td className="num">{e.forecast || "—"}</Td>
                          <Td className="num">{e.previous || "—"}</Td>
                          <Td className="whitespace-normal text-xs text-slate-500">{symbolsFor(data, e).join(", ")}</Td>
                          <Td><PhaseBadge data={data} e={e} now={now} /></Td>
                        </tr>
                      );
                    }),
                  ])}
                </Table>
              )}
            </Card>
            <Card title="Gold & silver headlines" action={<span className="text-xs text-slate-500">Updated {ago(data.headlines.fetched_at)}</span>}>
              {data.headlines.error && (
                <p className="mb-3 rounded-lg bg-amber-50 px-3 py-2 text-xs text-amber-800">Last download failed ({data.headlines.error}).</p>
              )}
              {!data.headlines.items.length ? (
                <Empty>No headlines yet.</Empty>
              ) : (
                <ul className="divide-y divide-slate-100">
                  {data.headlines.items.map((h) => (
                    <li key={h.title} className="flex items-start gap-3 py-2.5">
                      <span className="flex shrink-0 gap-1 pt-0.5">
                        {h.tags.map((t) => <Badge key={t} tone={t === "gold" ? "amber" : "gray"}>{t}</Badge>)}
                      </span>
                      <span className="flex-1 text-sm">
                        {h.link ? (
                          <a href={h.link} target="_blank" rel="noopener noreferrer" className="text-slate-800 hover:text-indigo-700">
                            {h.title} <ExternalLink size={12} className="inline" />
                          </a>
                        ) : h.title}
                        <span className="block text-xs text-slate-500">{h.source} · {ago(h.published)}</span>
                      </span>
                    </li>
                  ))}
                </ul>
              )}
            </Card>
          </div>
          <div className="space-y-6">
            <SettingsCard key={JSON.stringify(data.settings)} data={data} onSaved={refresh} />
            <Card title="What the news filter did">
              {!data.actions.length ? (
                <Empty>Nothing yet.</Empty>
              ) : (
                <ul className="space-y-2 text-sm">
                  {data.actions.map((a) => (
                    <li key={a.id}>
                      <span className="block text-xs text-slate-500">{dateTime(a.at)}</span>
                      {actionText(a)}
                    </li>
                  ))}
                </ul>
              )}
            </Card>
          </div>
        </div>
      )}
    </div>
  );
}
