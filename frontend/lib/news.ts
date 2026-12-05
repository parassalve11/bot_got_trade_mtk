import type { NewsData, NewsEvent } from "@/lib/types";

/** Same rule as the bot: the event's impact is one the filter acts on (alerts play even if the filter is off). */
export function blocks(data: NewsData, e: NewsEvent): boolean {
  return (data.settings.impacts as string[]).includes(e.impact);
}

export function sameLocalDay(epoch: number, ref = new Date()): boolean {
  const d = new Date(epoch * 1000);
  return d.getFullYear() === ref.getFullYear() && d.getMonth() === ref.getMonth() && d.getDate() === ref.getDate();
}

export function dayKey(epoch: number): string {
  const d = new Date(epoch * 1000);
  return `${d.getFullYear()}-${d.getMonth()}-${d.getDate()}`;
}

export function clock(epoch: number): string {
  return new Date(epoch * 1000).toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit" });
}

export function dayLabel(epoch: number): string {
  const today = new Date();
  const tomorrow = new Date(today.getTime() + 86400_000);
  if (sameLocalDay(epoch, today)) return "Today";
  if (sameLocalDay(epoch, tomorrow)) return "Tomorrow";
  return new Date(epoch * 1000).toLocaleDateString("en-GB", { weekday: "long", day: "2-digit", month: "short" });
}

export function countdown(seconds: number): string {
  const s = Math.abs(Math.round(seconds));
  const h = Math.floor(s / 3600);
  const m = Math.floor((s % 3600) / 60);
  if (h) return `${h}h ${m}m`;
  if (m) return `${m}m`;
  return `${s}s`;
}

export type EventPhase = "upcoming" | "protect" | "blocked" | "done";

/** Where `now` sits relative to the bot's windows for this event. */
export function phase(data: NewsData, e: NewsEvent, now: number): EventPhase {
  const s = data.settings;
  if (now > e.time + s.block_after_min * 60) return "done";
  if (now >= e.time - s.block_before_min * 60) return "blocked";
  if (s.protect_mode !== "off" && now >= e.time - s.protect_min * 60) return "protect";
  return "upcoming";
}

export function symbolsFor(data: NewsData, e: NewsEvent): string[] {
  return data.symbols_by_currency[e.country] ?? [];
}

export const PROTECT_TEXT: Record<NewsData["settings"]["protect_mode"], string> = {
  off: "Open trades are left alone (their stop-loss stays)",
  profit: "Trades in profit are closed to lock the profit; trades in loss keep their stop",
  all: "All open trades on the affected symbols are closed",
};
