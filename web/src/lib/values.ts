/** Display text for any value Relate returns: properties, cells, parameters. */
import type { WireValue } from "@/relate/types";

import { formatNumber } from "./format";

const MAX_LIST = 6;

function isPoint(value: Record<string, WireValue>): value is { x: number; y: number } & Record<string, WireValue> {
  return typeof value.x === "number" && typeof value.y === "number" && ("srid" in value || "crs" in value);
}

function coordinate(value: number, positive: string, negative: string) {
  return `${formatNumber(Math.abs(value), 4)}° ${value >= 0 ? positive : negative}`;
}

export function formatValue(value: WireValue | undefined): string {
  if (value === undefined || value === null) return "null";
  if (typeof value === "string") return value;
  if (typeof value === "boolean") return value ? "true" : "false";
  if (typeof value === "number") return Number.isInteger(value) ? formatNumber(value) : formatNumber(value, Math.abs(value) < 10 ? 3 : 2);
  if (Array.isArray(value)) {
    if (value.length > MAX_LIST && value.every((v) => typeof v === "number")) return `[${formatNumber(value.length)} numbers]`;
    const shown = value.slice(0, MAX_LIST).map(formatValue).join(", ");
    return `[${shown}${value.length > MAX_LIST ? `, … ${formatNumber(value.length - MAX_LIST)} more` : ""}]`;
  }
  if ("kind" in value && value.kind === "node" && Array.isArray(value.labels)) {
    const props = value.properties as Record<string, WireValue> | undefined;
    const id = props?.id;
    const labels = (value.labels as WireValue[]).filter((l): l is string => typeof l === "string");
    return `(:${labels.join(":")}${typeof id === "string" ? ` ${id}` : ""})`;
  }
  if ("kind" in value && value.kind === "relationship" && typeof value.type === "string") return `[:${value.type}]`;
  const record = value as Record<string, WireValue>;
  if (isPoint(record)) return `${coordinate(record.y, "N", "S")}, ${coordinate(record.x, "E", "W")}`;
  if (Array.isArray(record.values)) return `vector of ${formatNumber(record.values.length)}`;
  return `{${Object.entries(record)
    .map(([k, v]) => `${k}: ${formatValue(v)}`)
    .join(", ")}}`;
}

/** Ids of graph entities in a value: node ids, or strings that name a known entity. */
export function entityIds(value: WireValue | undefined, known: ReadonlySet<string>, out = new Set<string>()): Set<string> {
  if (typeof value === "string") {
    if (known.has(value)) out.add(value);
  } else if (Array.isArray(value)) {
    for (const v of value) entityIds(v, known, out);
  } else if (value && typeof value === "object") {
    if ("kind" in value && value.kind === "node") {
      const id = (value.properties as Record<string, WireValue> | undefined)?.id;
      if (typeof id === "string" && known.has(id)) out.add(id);
    } else {
      for (const v of Object.values(value as Record<string, WireValue>)) entityIds(v, known, out);
    }
  }
  return out;
}
