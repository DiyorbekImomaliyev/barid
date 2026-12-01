import { createContext, useContext } from "react";

import type { Status } from "@/data/model";

/**
 * What a component placed inside the twin (as its child) may ask of it, without the view passing props:
 * - `setFloorStatus`: each floor's status for a replayed hour (closed floors' sill bands), or null for the model's own;
 * - `setBottomInset`: pixels the child covers at the bottom, so the framing keeps the model clear of it.
 */
export interface TwinControl {
  setFloorStatus: (status: ReadonlyMap<string, Status> | null) => void;
  setBottomInset: (px: number) => void;
}

export const TwinControlContext = createContext<TwinControl | null>(null);

export function useTwinControl(): TwinControl | null {
  return useContext(TwinControlContext);
}
