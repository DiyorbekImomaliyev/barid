import { createContext, useContext } from "react";

import type { Status } from "@/data/model";

/**
 * A state of the hotel tower other than tonight's (a preview): what each room tile and each floor band shows.
 * Anything not listed keeps tonight's look.
 */
export interface TowerLook {
  /** Colour token per room tile (the open floor's rooms). */
  rooms: ReadonlyMap<string, string>;
  /** Band per floor: a status, or null for none. */
  floors: ReadonlyMap<number, Status | null>;
  /** The ballroom band (level 1): a status, null for none, undefined to keep it. */
  ballroom?: Status | null;
  /** Rooms the previewed action changes: their tiles get a light outline. */
  changed: ReadonlySet<string>;
  /** Keep the podium in the frame with a floor open (the ballroom is in it). */
  podium?: boolean;
}

/**
 * What a component given to the tower as its child may ask of it, without the view passing props. The child renders
 * under the tower's canvas (in the same card), so the tower keeps its size.
 */
export interface TowerControl {
  setLook: (look: TowerLook | null) => void;
}

export const TowerControlContext = createContext<TowerControl | null>(null);

export function useTowerControl(): TowerControl | null {
  return useContext(TowerControlContext);
}

/** A room tile's colour token: humidity risk (H7) is a fault, any other rule waste, else the room's state. */
export function roomTone(r: { rule: string | null; state: string }): string {
  if (r.rule === "H7") return "fault-fill";
  if (r.rule) return "waste-fill";
  if (r.state === "occupied") return "text-3";
  if (r.state === "out" || r.state === "arrival") return "border-strong";
  return "scene-slab-side-a";
}

/** A floor's status from its rooms: humidity risk (H7) is a fault, any other rule is waste. */
export function floorStatusOf(rooms: readonly { floor: number; rule: string | null }[], f: number): Status | null {
  const hits = rooms.filter((r) => r.floor === f && r.rule);
  return hits.some((r) => r.rule === "H7") ? "fault" : hits.length ? "waste" : null;
}
