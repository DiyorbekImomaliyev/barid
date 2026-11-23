/** Typed reads from Relate result rows, which arrive as loosely typed wire values. */
import type { WireValue } from "@/relate/types";

type Cell = WireValue | undefined;
export type WireMap = Record<string, WireValue>;

export const str = (value: Cell): string | null => (typeof value === "string" ? value : null);
export const num = (value: Cell): number | null => (typeof value === "number" && Number.isFinite(value) ? value : null);
export const list = (value: Cell): WireValue[] => (Array.isArray(value) ? value : []);
export const strings = (value: Cell): string[] => list(value).filter((v): v is string => typeof v === "string");

export function map(value: Cell): WireMap | null {
  return value !== null && typeof value === "object" && !Array.isArray(value) ? (value as WireMap) : null;
}

export const maps = (value: Cell): WireMap[] => list(value).map(map).filter((v): v is WireMap => v !== null);

/** `{id, name, label}` maps that several queries return for entities. */
export interface EntityRef {
  id: string;
  name: string;
  label: string | null;
}

export function entities(value: Cell): EntityRef[] {
  return maps(value).flatMap((m) => {
    const id = str(m.id);
    return id ? [{ id, name: str(m.name) ?? id, label: str(m.label) }] : [];
  });
}
