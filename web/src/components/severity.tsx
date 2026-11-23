import { CircleAlert, CircleCheck, CircleDot, Info, OctagonAlert, TriangleAlert } from "lucide-react";

import { formatNumber } from "@/lib/format";
import { severityLabel, severityLevel, type SeverityLevel } from "@/lib/severity";

import { Badge, type BadgeTone } from "./ui/badge";

const LOOK: Record<SeverityLevel, { tone: BadgeTone; Icon: typeof Info }> = {
  critical: { tone: "critical", Icon: OctagonAlert },
  high: { tone: "serious", Icon: TriangleAlert },
  medium: { tone: "warning", Icon: CircleAlert },
  low: { tone: "neutral", Icon: Info },
};

/** Severity as icon shape, word and score, so colour is never the only cue. */
export function SeverityBadge({ score, showScore = true }: { score: number | null | undefined; showScore?: boolean }) {
  const { tone, Icon } = LOOK[severityLevel(score)];
  return (
    <Badge tone={tone} title={`Severity ${formatNumber(score, 2)} of 1`}>
      <Icon aria-hidden />
      {severityLabel(score)}
      {showScore ? <span className="font-mono tabular opacity-80">{formatNumber(score, 2)}</span> : null}
    </Badge>
  );
}

export function SeverityDot({ score }: { score: number | null | undefined }) {
  const level = severityLevel(score);
  const colour = { critical: "bg-critical", high: "bg-serious", medium: "bg-warning", low: "bg-fg-3" }[level];
  return <span aria-hidden className={`inline-block size-2 shrink-0 rounded-full ${colour}`} />;
}

export function FaultStatus({ status }: { status: string | null | undefined }) {
  if (status === "resolved") {
    return (
      <Badge tone="good">
        <CircleCheck aria-hidden />
        Resolved
      </Badge>
    );
  }
  return (
    <Badge tone="outline">
      <CircleDot aria-hidden />
      {status ? status.charAt(0).toUpperCase() + status.slice(1) : "Unknown"}
    </Badge>
  );
}
