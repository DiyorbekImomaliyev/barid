import { LayoutDashboard, Network, SquareTerminal, TrendingDown, TriangleAlert } from "lucide-react";

/** The five views, in nav order; the number keys 1–5 jump to them. */
export const NAV = [
  { to: "/", label: "Overview", short: "Overview", icon: LayoutDashboard },
  { to: "/topology", label: "Topology", short: "Topology", icon: Network },
  { to: "/faults", label: "Faults & judgments", short: "Faults", icon: TriangleAlert },
  { to: "/savings", label: "Savings", short: "Savings", icon: TrendingDown },
  { to: "/console", label: "Query console", short: "Console", icon: SquareTerminal },
] as const;
