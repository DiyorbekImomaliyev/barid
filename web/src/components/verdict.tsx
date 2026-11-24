import { CircleAlert, CircleCheck, CircleDashed, TrendingUp } from "lucide-react";
import type { ReactNode } from "react";

import { verdictLook, type VerdictTone } from "@/lib/outcome";

import { Badge } from "./ui/badge";

const ICONS: Record<VerdictTone, ReactNode> = {
  good: <CircleCheck aria-hidden />,
  warning: <CircleAlert aria-hidden />,
  neutral: <CircleDashed aria-hidden />,
  critical: <TrendingUp aria-hidden />,
};

export function VerdictIcon({ verdict }: { verdict: string | null | undefined }) {
  const look = verdictLook(verdict);
  return look ? ICONS[look.tone] : null;
}

/** The Outcome's verdict: icon and words, never colour alone. */
export function VerdictBadge({ verdict, full = false }: { verdict: string | null | undefined; full?: boolean }) {
  const look = verdictLook(verdict);
  if (!look) return null;
  return (
    <Badge tone={look.tone} title={look.meaning}>
      {ICONS[look.tone]}
      {full ? look.label : look.short}
    </Badge>
  );
}
