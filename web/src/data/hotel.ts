/** The hotel tower: its rooms, the states a room can be in, and the words for them. Everything else comes from the store. */

/** The hotel's bundle (`public/data/<site>/`), and the site its copy is kept under. */
export const HOTEL_SITE = "qa-doh-hotel";

/**
 * What a room is at the hour on screen. The store knows a stay (rented, unrented, out of order, arriving) and whether a
 * finding says the guest is out; it holds no door or key-card reading for the evening, so "out" is shown only where a
 * finding of the store says it.
 */
export type RoomState = "rented" | "out" | "unrented" | "ooo" | "arrival";

export const ROOM_STATES: readonly RoomState[] = ["rented", "out", "arrival", "unrented", "ooo"];

export const STATE_WORD: Readonly<Record<RoomState, string>> = {
  rented: "Rented",
  out: "Rented, guest out",
  arrival: "Arriving today",
  unrented: "Unrented",
  ooo: "Out of order",
};

export interface HotelRoom {
  id: string;
  /** The number on the door, as the hotel and its property system name it. */
  number: string;
  name: string;
  /** The zone the room's fan coil serves; its readings are named after it. */
  zone: string;
  floorId: string;
  /** The floor's level. */
  floor: number;
  /** Position on the floor, 1 up, by room number. */
  n: number;
}

/** The tower's shape: floors from the top down, every guest room, and the last day its stays are known for. */
export interface Tower {
  floors: number[];
  rooms: HotelRoom[];
  perFloor: number;
  /** The last night the property system's stays cover, `YYYY-MM-DD`. */
  lastDay: string;
}
