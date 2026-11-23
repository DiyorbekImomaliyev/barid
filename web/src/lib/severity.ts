/** Fault severity (0–1, from the rule engine) as a four-step scale shared by every view. */

export type SeverityLevel = "critical" | "high" | "medium" | "low";

export const SEVERITY_LEVELS: readonly { level: SeverityLevel; label: string; min: number }[] = [
  { level: "critical", label: "Critical", min: 0.75 },
  { level: "high", label: "High", min: 0.5 },
  { level: "medium", label: "Medium", min: 0.25 },
  { level: "low", label: "Low", min: 0 },
];

export function severityLevel(score: number | null | undefined): SeverityLevel {
  const value = score ?? 0;
  return (SEVERITY_LEVELS.find((s) => value >= s.min) ?? { level: "low" }).level;
}

export function severityLabel(score: number | null | undefined): string {
  const level = severityLevel(score);
  return SEVERITY_LEVELS.find((s) => s.level === level)?.label ?? "Low";
}

/** CSS colour token for a severity, for canvases and SVG that cannot use classes. */
export const SEVERITY_TOKEN: Record<SeverityLevel, string> = {
  critical: "--critical",
  high: "--serious",
  medium: "--warning",
  low: "--fg-3",
};
