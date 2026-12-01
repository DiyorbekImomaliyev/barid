import type { Annotations } from "@/data/types";

/**
 * Sample annotations: states the stores cannot hold yet (people's notes, a dismissal). The fixture source serves them
 * as the `annotations` field, so every screen that shows them carries the "Sample" pill.
 * - Notes from two roles on the classroom fix: both show, and the finding stays open until one of them decides.
 * - One finding dismissed for now (J-404ae152748c, a real agent judgment), by a sample person.
 */
export const SAMPLE_ANNOTATIONS: Annotations = {
  notes: {
    "J-e8ced5148a09": [
      { role: "Facility manager", at: "30 Dec, 16:10", text: "Rooms 107 to 112 may be used for exam marking this week. Hold off." },
      { role: "Energy manager", at: "31 Dec, 07:40", text: "Marking is in the staff room, not these rooms. Hold them at 26 °C again." },
    ],
  },
  dismissed: {
    by: "Energy manager",
    at: "30 Dec, 17:20",
    reason: "Not now",
    note: "Decide after the break-day change; it changes the same air unit.",
    until: "4 Jan",
  },
};
