"use client";

import Link from "next/link";
import { GroupPage } from "@/components/group-page";

export default function SwingPage() {
  return (
    <GroupPage
      group="swing"
      label="1-hour"
      title="Swing · 1-hour"
      intro={
        <>
          Trades on 1-hour charts (and higher), kept separate from the 15-minute{" "}
          <Link href="/intraday" className="font-medium text-indigo-600 hover:underline">Intraday</Link> and 5-minute{" "}
          <Link href="/scalping" className="font-medium text-indigo-600 hover:underline">Scalping</Link> trades.
          A trade usually lasts several hours to a few days.
        </>
      }
    />
  );
}
