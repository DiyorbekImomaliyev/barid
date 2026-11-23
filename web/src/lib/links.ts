/** URLs between views, so every selection can be linked, shared and reloaded. */
import type { AppQuery } from "@/data/queries";
import type { Params } from "@/relate/types";

function withSearch(path: string, entries: Record<string, string | undefined>): string {
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(entries)) if (value) search.set(key, value);
  const text = search.toString();
  return text ? `${path}?${text}` : path;
}

/** Open a named explorer query in the console, or a free statement when it has no id. */
export function consoleHref(query: Pick<AppQuery, "statement"> & Partial<Pick<AppQuery, "id">>, params: Params = {}) {
  const p = Object.keys(params).length ? JSON.stringify(params) : undefined;
  return query.id ? withSearch("/console", { q: query.id, p }) : withSearch("/console", { cypher: query.statement, p });
}

export function topologyHref(options: { focus?: string; fault?: string; highlight?: readonly string[] } = {}) {
  return withSearch("/topology", {
    focus: options.focus,
    fault: options.fault,
    highlight: options.highlight?.length ? options.highlight.join(",") : undefined,
  });
}

export function faultHref(id: string) {
  return withSearch("/faults", { fault: id });
}
