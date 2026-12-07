import { Popover } from "radix-ui";
import { Link } from "react-router";

import { RunFacts, StoreQueryChip } from "@/components/query-chip";
import type { InboxCard } from "@/data/contract";
import { roleName } from "@/data/fields/audit";
import { runOnCopy, usePromise } from "@/data/fields/ask-graph";
import { storeTime } from "@/data/fields/today";
import { HOTEL_SITE } from "@/data/hotel";
import { dayYear, time } from "@/lib/format";
import { tokenNumber } from "@/lib/tokens";
import type { RunResult } from "@/relate/types";

const LIMIT = 10;

interface Trail {
  text: string;
  role: string | null;
  at: string | null;
  effect: string;
  about: string;
  rules: string[];
  source: { seq: number | null; kind: string | null; hash: string | null } | null;
}

const str = (v: unknown) => (typeof v === "string" ? v : null);
const rec = (v: unknown) => (v !== null && typeof v === "object" && !Array.isArray(v) ? (v as Record<string, unknown>) : null);

function trailsOf(run: RunResult): Trail[] {
  return run.rows.map((r) => {
    const note = rec(r.note) ?? {};
    const about = rec(r.about) ?? {};
    const source = rec(r.source);
    return {
      text: str(note.text) ?? "",
      role: str(note.by_role),
      at: str(note.recorded_at),
      effect: str(r.effect) ?? "in_force",
      about: str(about.name) ?? str(about.id) ?? "",
      rules: Array.isArray(r.silences) ? r.silences.filter((x): x is string => typeof x === "string") : [],
      source: source ? { seq: typeof source.seq === "number" ? source.seq : null, kind: str(source.kind), hash: str(source.hash) } : null,
    };
  });
}

const EFFECT: Readonly<Record<string, string>> = { suppresses: "Keeps it quiet", lowers_rank: "Ranks it lower", in_force: "In force" };

function TrailBody({ site, card }: { site: string; card: InboxCard }) {
  const params = { card: card.id, limit: LIMIT };
  const read = usePromise(`${site}|${card.id}|${card.state}|${card.notes.length}`, () => runOnCopy(site, "agent_memory_trail", params));
  if (read.phase === "loading") return <p className="p-4 type-copy-13 text-text-2">Reading the trail on your copy…</p>;
  if (read.phase === "error") return <p className="p-4 type-copy-13 text-text-2">{read.error.message}</p>;
  const trails = trailsOf(read.value);
  return (
    <>
      <ol className="flex flex-col divide-y divide-border-subtle">
        {trails.map((t, i) => {
          const at = storeTime(t.at);
          return (
            <li key={i} data-trail-effect={t.effect} className="grid grid-cols-[6.5rem_1fr] gap-x-3 gap-y-1 px-4 py-3 type-copy-12">
              <span className="text-text-2">{EFFECT[t.effect] ?? t.effect}</span>
              <span className="type-copy-13 text-text">“{t.text}”</span>
              <span className="text-text-2">Written by</span>
              <span className="text-text">
                {roleName(t.role)}
                {at ? `, ${dayYear(at)} ${time(at)}` : ""}
              </span>
              <span className="text-text-2">About</span>
              <span className="text-text">{t.about}</span>
              <span className="text-text-2">Rule</span>
              <span className="text-text" data-trail-rules={t.rules.join(" ")}>
                {t.rules.length ? t.rules.map((r) => (r === card.finding.rule ? (card.finding.rule_title ?? r) : r)).join(", ") : "Every rule of the place"}
              </span>
              <span className="text-text-2">From</span>
              <span className="text-text" data-trail-source={t.source?.seq ?? ""}>
                {t.source ? (
                  <>
                    Ledger event {t.source.seq ?? "?"} <span className="type-mono-12 text-text-3">{t.source.hash?.slice(0, 15)}…</span>
                  </>
                ) : (
                  "No ledger event"
                )}
              </span>
            </li>
          );
        })}
      </ol>
      <div className="flex flex-wrap items-center justify-between gap-2 border-t border-border-subtle px-4 py-2.5 type-copy-12 text-text-2">
        <span className="flex flex-wrap items-center gap-x-2">
          <RunFacts run={read.value} />
        </span>
        <span className="flex items-center gap-3">
          <StoreQueryChip query="agent_memory_trail" params={params} label="The trail" run={read.value} />
          <Link to={`/audit${site === HOTEL_SITE ? "?site=hotel&" : "?"}finding=${encodeURIComponent(card.finding.id)}`} className="type-label-13 text-accent hover:underline">
            Open in Audit
          </Link>
        </span>
      </div>
    </>
  );
}

/**
 * "Why this is quiet": one line on a card memory has quietened, opening the trail behind it on the site's copy
 * (`agent_memory_trail`): the note, who wrote it and when, the place and rule it applies to, and the ledger event it came
 * from. Nothing is read until it opens.
 */
export function WhyQuiet({ site, card }: { site: string; card: InboxCard }) {
  return (
    <Popover.Root>
      <Popover.Trigger className="self-start rounded-(--radius-sm) type-copy-12 text-text-2 underline decoration-border-strong decoration-dotted underline-offset-2 hover:text-text">
        Why this is quiet
      </Popover.Trigger>
      <Popover.Portal>
        <TrailPopover site={site} card={card} />
      </Popover.Portal>
    </Popover.Root>
  );
}

/** The open popover: drawn only once it opens, so its page measures are read in a browser. */
function TrailPopover({ site, card }: { site: string; card: InboxCard }) {
  return (
    <Popover.Content
      aria-label="Why this is quiet"
      align="start"
      sideOffset={tokenNumber("space-unit") * 2}
      collisionPadding={16}
      className="z-(--z-popover) flex max-h-(--popover-max-h) w-(--popover-w) max-w-[calc(100vw-2rem)] flex-col overflow-auto rounded-(--radius-md) border border-border bg-raised shadow-e2"
    >
      <TrailBody site={site} card={card} />
    </Popover.Content>
  );
}
