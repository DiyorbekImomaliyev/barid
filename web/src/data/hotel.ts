/** The hotel tower: room states, the rules that watch them, and the tower's shape (floors 17 down to 3, 20 rooms each). */

export type RoomState = "occupied" | "out" | "unrented" | "arrival" | "ooo";
export type HotelRule = "H1" | "H2" | "H7";

export interface HotelRoom {
  id: string;
  floor: number;
  n: number;
  state: RoomState;
  /** Words for "since when" in this state. */
  since: string;
  setpoint: number;
  temp: number;
  valve: number;
  rh: number;
  rule: HotelRule | null;
}

export interface HotelFinding {
  id: string;
  rule: "H1" | "H2" | "H3" | "H7";
  status: "waste" | "fault";
  title: string;
  place: string;
  rooms: string[];
  floors: number[];
  why: string;
  guard: string;
  /** The guard as a short label beside the action, so the safety reads before the click. */
  guardShort: string;
  action: string;
  done: string;
}

export interface Hotel {
  floors: number[];
  rooms: HotelRoom[];
  findings: HotelFinding[];
  rented: number;
  now: string;
}

/** Prefix for hotel actions in the shared decision store. */
export const HOTEL_KEY = "hotel:";

export const FLOORS = Array.from({ length: 15 }, (_, i) => 17 - i);
export const PER_FLOOR = 20;
