import type { Status } from "@/data/model";

/** Tailwind classes per status, from the tokens. */
export const FG: Record<Status, string> = {
  fault: "text-fault-fg",
  waste: "text-waste-fg",
  verify: "text-verify-fg",
  ok: "text-ok-fg",
  dismissed: "text-text-2",
};
export const SUBTLE: Record<Status, string> = {
  fault: "bg-fault-subtle",
  waste: "bg-waste-subtle",
  verify: "bg-verify-subtle",
  ok: "bg-ok-subtle",
  dismissed: "bg-overlay",
};
export const ON: Record<Status, string> = {
  fault: "text-on-fault",
  waste: "text-on-waste",
  verify: "text-on-verify",
  ok: "text-on-ok",
  dismissed: "text-text",
};
