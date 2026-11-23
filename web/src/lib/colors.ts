/**
 * Theme tokens as concrete sRGB colours for canvas and SVG renderers (Cytoscape cannot
 * parse oklch()). Painting one pixel lets the browser do the colour conversion.
 */
import { useMemo } from "react";

import { useTheme } from "./theme";

let context: CanvasRenderingContext2D | null = null;

export function tokenColor(token: string): string {
  const value = getComputedStyle(document.documentElement).getPropertyValue(token).trim();
  context ??= document.createElement("canvas").getContext("2d", { willReadFrequently: true });
  if (!context || !value) return value || "#888";
  context.clearRect(0, 0, 1, 1);
  context.fillStyle = "#000";
  context.fillStyle = value;
  context.fillRect(0, 0, 1, 1);
  const [r = 0, g = 0, b = 0, a = 255] = context.getImageData(0, 0, 1, 1).data;
  return a === 255 ? `rgb(${String(r)}, ${String(g)}, ${String(b)})` : `rgba(${String(r)}, ${String(g)}, ${String(b)}, ${(a / 255).toFixed(3)})`;
}

/** Resolve a set of tokens, again whenever the theme changes. */
export function useColors<K extends string>(tokens: Record<K, string>): Record<K, string> {
  const { resolved } = useTheme();
  const key = JSON.stringify(tokens);
  return useMemo(() => {
    const out = {} as Record<K, string>;
    for (const [name, token] of Object.entries(JSON.parse(key) as Record<K, string>) as [K, string][]) {
      out[name] = tokenColor(token);
    }
    return out;
    // `resolved` re-reads the tokens after a theme switch.
  }, [key, resolved]); // eslint-disable-line react-hooks/exhaustive-deps
}
