import type { Group } from "@/lib/types";

/** The three dashboard sections, in display order. A trade with no group counts as swing (1-hour). */
export const SECTIONS: { group: Group; label: string; href: string }[] = [
  { group: "swing", label: "Swing · 1-hour", href: "/swing" },
  { group: "intraday", label: "Intraday · 15-minute", href: "/intraday" },
  { group: "scalping", label: "Scalping · 5-minute", href: "/scalping" },
];

export function groupOf(row: { group?: Group }): Group {
  return row.group ?? "swing";
}

export function sectionLabel(group: Group | undefined): string {
  return SECTIONS.find((s) => s.group === (group ?? "swing"))?.label ?? "Swing · 1-hour";
}
