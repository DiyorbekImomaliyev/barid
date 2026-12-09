import { Ban, Check, ChevronDown, ChevronRight, EyeOff, StickyNote, Undo2 } from "lucide-react";
import { useState, type ReactNode } from "react";
import { Link } from "react-router";

import type { AuditRow, Verb } from "@/data/fields/audit";
import { SITE } from "@/data/fields/bundle";
import { useInbox, type TodayItem } from "@/data/fields/today";
import { WorkOrderButton } from "@/components/work-order-button";
import { HOTEL_SITE } from "@/data/hotel";
import { useSite } from "@/data/prefs";
import { ScreenContext } from "@/data/use-data";
import { dayYear, time } from "@/lib/format";

const WORD: Record<Verb, { what: string; icon: ReactNode }> = {
  approved: { what: "Approved", icon: <Check aria-hidden className="size-(--icon-sm) text-ok-fg" /> },
  dismissed: { what: "Dismissed", icon: <EyeOff aria-hidden className="size-(--icon-sm) text-text-3" /> },
  withdrawn: { what: "Undid an approval of", icon: <Undo2 aria-hidden className="size-(--icon-sm) text-text-2" /> },
  noted: { what: "Added a note on", icon: <StickyNote aria-hidden className="size-(--icon-sm) text-text-2" /> },
  retracted: { what: "Withdrew a note on", icon: <Ban aria-hidden className="size-(--icon-sm) text-text-2" /> },
};

/** The raw record, for whoever checks it by hand: what was hashed, and the two hashes that link it to its neighbour. */
function RawRecord({ row }: { row: AuditRow }) {
  const { event } = row;
  return (
    <dl className="grid gap-x-3 gap-y-1 rounded-(--radius-md) bg-bg px-3 py-2 type-copy-12 text-text-2 [grid-template-columns:max-content_minmax(0,1fr)]">
      <dt>Event</dt>
      <dd className="type-mono-12 break-all text-text">
        {event.id} · {event.kind} · {event.at}
      </dd>
      <dt>Payload</dt>
      <dd className="type-mono-12 break-all text-text">{event.payload_json}</dd>
      <dt>Hash</dt>
      <dd className="type-mono-12 break-all text-text">{event.hash}</dd>
      <dt>Previous</dt>
      <dd className="type-mono-12 break-all text-text">{event.prev_hash}</dd>
    </dl>
  );
}

/**
 * A card's title when its event names only the card's id (a note's event records the note, not the card): read from the
 * inbox on the same copy once it is there, never holding the screen; "a card" until then.
 */
function CardTitle({ id }: { id: string }) {
  const { inbox } = useInbox(useSite() === "hotel" ? HOTEL_SITE : SITE);
  const title = inbox.phase === "ready" ? inbox.value.items.find((i) => i.card.id === id)?.card.title : undefined;
  return <>{title ?? "a card"}</>;
}

/** One decision or note in the log: what was decided, on what, by whom and when; why and the ids open with the record. */
export function LedgerRow({ row, focused, order, site: store }: { row: AuditRow; focused: boolean; order?: TodayItem | undefined; site: string }) {
  const [open, setOpen] = useState(false);
  // A hotel card's Review carries the site: findings belong to the campus unless told otherwise.
  const site = useSite() === "hotel" ? "&site=hotel" : "";
  const { what, icon } = WORD[row.verb];
  const { card } = row;
  const place = card?.building ?? null;
  return (
    <li data-event={row.event.id} className="relative flex flex-col gap-1.5 px-4 py-3">
      {focused ? <span aria-hidden className="absolute inset-y-0 left-0 w-0.5 bg-accent" /> : null}
      <p className="flex flex-wrap items-baseline gap-x-1.5 type-copy-14 text-text">
        <span className="flex items-center gap-1.5 type-label-14">
          {icon}
          {what}
        </span>
        {card ? (
          <Link to={`/findings/${encodeURIComponent(card.id)}/review?from=audit${site}`} className="min-w-0 text-accent hover:underline">
            {card.title ?? (
              <ScreenContext value={false}>
                <CardTitle id={card.id} />
              </ScreenContext>
            )}
          </Link>
        ) : (
          <span className="text-text-2">a finding</span>
        )}
        {place ? <span className="text-text-2">· {place}</span> : null}
      </p>
      <p className="type-copy-12 text-text-2">
        {row.by}
        {row.at ? (
          <>
            {" · "}
            <time dateTime={row.at.toISOString()} className="tabular">
              {dayYear(row.at)}, {time(row.at)}
            </time>
          </>
        ) : null}
        {row.undoneBy ? <span className="ml-2 text-text">Undone</span> : null}
      </p>
      <div className="flex flex-wrap items-center gap-x-4">
        <button
          type="button"
          aria-expanded={open}
          onClick={() => {
            setOpen((v) => !v);
          }}
          className="-mx-1 inline-flex h-6 items-center gap-1 rounded-(--radius-sm) px-1 type-copy-12 text-text-2 hover:bg-hover hover:text-text"
        >
          {open ? <ChevronDown aria-hidden className="size-(--icon-sm)" /> : <ChevronRight aria-hidden className="size-(--icon-sm)" />}
          Show record
        </button>
        {/* An approval still in force: its work order, with this row's ledger event. */}
        {order ? <WorkOrderButton item={order} site={store} event={row.event} look="text" /> : null}
      </div>
      {/* Why it was decided, in the person's words, opens with the record: the list stays one line per decision. */}
      {open && row.reason ? <p className="max-w-(--measure) type-copy-13 text-text">{row.reason}</p> : null}
      {open ? <RawRecord row={row} /> : null}
    </li>
  );
}
