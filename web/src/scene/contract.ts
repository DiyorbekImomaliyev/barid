/**
 * The contract between the views (selection, findings, play) and the 3D scene.
 * The views own what is selected and why; the scene owns how it looks.
 */
import type { Status } from "@/data/model";

/** The selected finding. Only its zones carry a status fill; other findings' zones get an outline. */
export interface Focus {
  id: string;
  status: Status;
  building: string;
  floors: string[];
  zones: string[];
  /** Air-handling units that serve the finding's zones. */
  ahus: string[];
}

/** What one hop of a "why" path points at in the model. */
export type HopTarget =
  | { kind: "plant" }
  | { kind: "ets"; building: string }
  | { kind: "ahu"; ahus: string[] }
  | { kind: "zones"; zones: string[] }
  | { kind: "building"; building: string }
  /** A timetable: the scene outlines the air units it drives, never the whole building. */
  | { kind: "schedule"; ahus: string[] };

export interface PathHop {
  n: number;
  /** Short name shown on the canvas marker, e.g. "Cooling plant". */
  label: string;
  at: HopTarget;
}

/** A value drawn inside a zone on an open floor ("21.6°"); `cold` marks a reading below setpoint. */
export interface ZoneValue {
  text: string;
  cold?: boolean;
}

/** Pixels of the canvas covered by overlays (an open dock sheet, a caption card); framing keeps the focus clear of them. */
export interface Insets {
  top: number;
  right: number;
  bottom: number;
  left: number;
}
