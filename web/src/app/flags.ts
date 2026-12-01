import { useSearchParams } from "react-router";

/** URL flags that put any screen into a state that can be photographed. */
export interface Flags {
  camera: "auto" | "ortho" | "persp";
  dialog: "none" | "dismiss" | "query";
  lanes: "open" | "closed" | "nodata" | "loading";
  agent: "ready" | "empty" | "error";
  webgl: "on" | "off";
  /** `?at=2025-12-24T10:00` puts the one app time there (Doha time), for photographs of the scrubber. */
  at: string | null;
}

export function useFlags(): Flags {
  const [p] = useSearchParams();
  const pick = <T extends string>(key: string, allowed: readonly T[], fallback: T): T => {
    const v = p.get(key) as T | null;
    return v && allowed.includes(v) ? v : fallback;
  };
  return {
    camera: pick("camera", ["auto", "ortho", "persp"] as const, "auto"),
    dialog: pick("dialog", ["none", "dismiss", "query"] as const, "none"),
    lanes: pick("lanes", ["open", "closed", "nodata", "loading"] as const, "open"),
    agent: pick("agent", ["ready", "empty", "error"] as const, "ready"),
    webgl: pick("webgl", ["on", "off"] as const, "on"),
    at: p.get("at"),
  };
}
