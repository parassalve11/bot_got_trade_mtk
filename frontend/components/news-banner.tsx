"use client";

import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import { AlertTriangle, Newspaper } from "lucide-react";
import { usePoll } from "@/lib/api";
import { blocks, clock, countdown, phase, sameLocalDay } from "@/lib/news";
import type { NewsData, NewsEvent } from "@/lib/types";

/** Alert moments before each release (minutes). 0 = release time. */
const STAGES = [60, 15, 0];
const LATE_SECONDS = 180; // a page opened later than this after a stage does not replay it

function beep() {
  try {
    const ctx = new AudioContext();
    [0, 0.25, 0.5].forEach((t, i) => {
      const osc = ctx.createOscillator();
      const gain = ctx.createGain();
      osc.frequency.value = i === 2 ? 1046 : 784;
      gain.gain.setValueAtTime(0.15, ctx.currentTime + t);
      gain.gain.exponentialRampToValueAtTime(0.001, ctx.currentTime + t + 0.22);
      osc.connect(gain).connect(ctx.destination);
      osc.start(ctx.currentTime + t);
      osc.stop(ctx.currentTime + t + 0.23);
    });
  } catch {
    /* sound is best effort (browsers block it before the first click) */
  }
}

function alertOnce(e: NewsEvent, stage: number, now: number) {
  const key = `news-alert:${e.time}:${e.country}:${e.title}:${stage}`;
  const at = e.time - stage * 60;
  if (now < at || now - at > LATE_SECONDS || localStorage.getItem(key)) return;
  localStorage.setItem(key, String(now));
  const title = stage ? `${e.country} ${e.title} in ${stage} min` : `${e.country} ${e.title}: released now`;
  const body = stage
    ? `High-impact news at ${clock(e.time)}. Check open gold/silver trades.`
    : "Expect fast moves. The bot is not opening new trades on affected symbols.";
  beep();
  if ("Notification" in window && Notification.permission === "granted") {
    new Notification(title, { body, tag: key });
  }
}

export function useNow(intervalMs = 1000) {
  const [now, setNow] = useState(0); // 0 until mounted: the clock is never read during prerender
  useEffect(() => {
    const tick = () => setNow(Date.now() / 1000);
    const first = setTimeout(tick, 0);
    const t = setInterval(tick, intervalMs);
    return () => {
      clearTimeout(first);
      clearInterval(t);
    };
  }, [intervalMs]);
  return now;
}

/** All-day banner on every page when today has news the bot acts on; also plays the alerts. */
export function NewsBanner() {
  const { data } = usePoll<NewsData>("news", 60_000);
  const now = useNow();
  const fired = useRef(0);

  const today = data
    ? data.calendar.events.filter((e) => blocks(data, e) && sameLocalDay(e.time)).sort((a, b) => a.time - b.time)
    : [];

  useEffect(() => {
    if (!data || !now || Math.floor(now) === fired.current) return;
    fired.current = Math.floor(now);
    for (const e of data.calendar.events) {
      if (blocks(data, e)) STAGES.forEach((stage) => alertOnce(e, stage, now));
    }
  }, [data, now]);

  if (!data || !now || !today.length) return null;
  const s = data.settings;
  const live = today.find((e) => ["blocked", "protect"].includes(phase(data, e, now)));
  const next = today.find((e) => phase(data, e, now) === "upcoming");
  const urgent = Boolean(live);
  const lead = live ?? next;

  return (
    <div className={`border-t px-4 py-2 text-sm ${urgent ? "border-rose-200 bg-rose-50 text-rose-800" : "border-amber-200 bg-amber-50 text-amber-900"}`}>
      <div className="mx-auto flex max-w-7xl flex-wrap items-center gap-x-3 gap-y-1">
        {urgent ? <AlertTriangle size={16} /> : <Newspaper size={16} />}
        <strong>News day</strong>
        <span className="flex flex-wrap gap-x-3">
          {today.map((e) => {
            const p = phase(data, e, now);
            return (
              <span key={`${e.time}${e.title}`} className={p === "done" ? "text-slate-500 line-through" : ""}>
                {clock(e.time)} {e.country} {e.title}
              </span>
            );
          })}
        </span>
        {lead && (
          <span className="font-medium">
            {!s.enabled
              ? now < lead.time ? `· Release in ${countdown(lead.time - now)}` : "· Released"
              : phase(data, lead, now) === "blocked"
              ? now < lead.time
                ? `· Release in ${countdown(lead.time - now)}. No new trades until ${clock(lead.time + s.block_after_min * 60)}`
                : `· Released. No new trades until ${clock(lead.time + s.block_after_min * 60)}`
              : phase(data, lead, now) === "protect"
                ? `· Release in ${countdown(lead.time - now)}. Protecting open trades now`
                : `· Next in ${countdown(lead.time - now)}. New trades stop at ${clock(lead.time - s.block_before_min * 60)}`}
          </span>
        )}
        {!s.enabled && <span className="font-medium">· News filter is OFF</span>}
        <Link href="/news" className="ml-auto underline underline-offset-2">
          Details
        </Link>
      </div>
    </div>
  );
}
