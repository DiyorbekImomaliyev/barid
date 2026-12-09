import { ChartLine, CircleHelp, Coins, Compass, House, BedDouble, Settings, ShieldCheck } from "lucide-react";
import type { LucideIcon } from "lucide-react";

import type { Site } from "@/data/prefs";

export interface NavItem {
  to: string;
  /** Where the item opens, when that differs from the place it marks (Charts opens on a long view). */
  href?: string;
  label: string;
  icon: LucideIcon;
  shortcut: string;
}

/**
 * Seven flat, labelled items and one divider, no headings. A place earns an item only if it holds
 * something no other place holds: Today lists every finding ("All"), so there is no Findings item. The home reads
 * "Today" on the campus and "Tonight" on the hotel and carries the count; the site menu switches sites.
 */
export const HOME_CAMPUS: NavItem = { to: "/today", label: "Today", icon: House, shortcut: "G H" };
export const HOME_HOTEL: NavItem = { to: "/tonight", label: "Tonight", icon: BedDouble, shortcut: "G H" };

export const NAV: NavItem[] = [
  { to: "/explore", label: "Explore", icon: Compass, shortcut: "G E" },
  // From the rail, Charts opens on 16–31 Dec, the readable default; the year is one click away.
  { to: "/charts", href: "/charts", label: "Charts", icon: ChartLine, shortcut: "G C" },
  { to: "/savings", label: "Savings", icon: Coins, shortcut: "G S" },
  { to: "/audit", label: "Audit", icon: ShieldCheck, shortcut: "G A" },
];

export const NAV_BOTTOM: NavItem[] = [
  { to: "/settings", label: "Settings", icon: Settings, shortcut: "G ," },
  { to: "/help", label: "Help", icon: CircleHelp, shortcut: "?" },
];

/**
 * The sites with a recorded run of the live twin: only the campus's bundle carries one (`live` in its manifest). The
 * site menu offers Live only on these; `nav.test.ts` holds the list to the bundles.
 */
export const LIVE_SITES: readonly Site[] = ["campus"];
