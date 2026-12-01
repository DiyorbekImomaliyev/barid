import type { Status } from "@/data/model";

/**
 * What the hotel tower shows: a colour token for each room tile (the open floor's rooms), a band for each floor that
 * needs someone, and the rooms to outline. Anything not listed keeps the plain look.
 */
export interface TowerLook {
  rooms: ReadonlyMap<string, string>;
  floors: ReadonlyMap<number, Status>;
  /** Rooms to outline: the rooms of the selected card. */
  changed: ReadonlySet<string>;
}
