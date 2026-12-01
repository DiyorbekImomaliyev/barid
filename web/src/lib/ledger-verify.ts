/**
 * The ledger's check, run in the browser: the same rules `barid audit verify` applies (`barid.agent.audit.verify`),
 * with the same canonical JSON and SHA-256 the writer uses (`eventHash`). Nothing here reads the graph: it takes the
 * chain's events in order and the head the store was published with, and says whether the chain holds.
 *
 * What the check proves is that no event changed after its head was published. Whoever can write the store could
 * build a whole new chain; publishing the head is what makes that visible.
 */
import { canonicalJson, eventHash, GENESIS_PREV_HASH, LEDGER_KINDS, type LedgerEvent } from "@/data/contract";

export type ChainEvent = LedgerEvent;

export interface Verdict {
  /** How many events the chain holds. */
  events: number;
  /** The last event, or null for an empty chain. */
  head: ChainEvent | null;
  /** The id of the first event that breaks the chain, or null. */
  firstBad: string | null;
  /** Why it breaks, in plain words, or null. */
  problem: string | null;
  /** The head the store was published with (`Bundle.ledger_head`), or null. */
  published: string | null;
  /** The position of the event with the published hash; null when none has it. */
  builtThrough: number | null;
  /** Events added after the published head, such as the decisions made in this browser. */
  after: number;
  ok: boolean;
}

/** True when the text is JSON that is already in canonical form. */
function isCanonical(text: string): boolean {
  try {
    return canonicalJson(JSON.parse(text)) === text;
  } catch {
    return false;
  }
}

/** The first rule `event` breaks at `position`, after an event whose hash is `prev`: Python's `_problem`, in its order. */
async function problemOf(event: ChainEvent, position: number, prev: string, site: string | undefined): Promise<string | null> {
  if (event.seq !== position) return `it is number ${String(event.seq)} where ${String(position)} belongs: an event is missing or repeated`;
  if ((position === 0) !== (event.kind === "genesis") || !LEDGER_KINDS.includes(event.kind)) {
    return `kind '${event.kind}' cannot stand at position ${String(position)}`;
  }
  if (event.id !== `E-${String(site)}-${String(event.seq)}`) return `its id is not E-${String(site)}-${String(event.seq)}`;
  if (event.prev_hash !== prev) return "its prev_hash is not the hash of the event before it";
  const { hash, ...body } = event;
  if ((await eventHash(body)) !== hash) return "its content does not give its hash: the event was changed after it was written";
  if (!isCanonical(event.payload_json)) return "its payload is not canonical JSON";
  return null;
}

/** Recompute the chain from its genesis, oldest event first, and compare its head with the published one. */
export async function verifyChain(chain: readonly ChainEvent[], published: string | null): Promise<Verdict> {
  const head = chain.at(-1) ?? null;
  const verdict = (firstBad: string | null, problem: string | null): Verdict => {
    const at = published === null ? -1 : chain.findIndex((e) => e.hash === published);
    return {
      events: chain.length,
      head,
      firstBad,
      problem,
      published,
      builtThrough: at < 0 ? null : at,
      after: at < 0 ? 0 : chain.length - 1 - at,
      ok: problem === null,
    };
  };
  let prev = GENESIS_PREV_HASH;
  const site = chain[0]?.subject;
  for (const [position, event] of chain.entries()) {
    const problem = await problemOf(event, position, prev, site);
    if (problem !== null) return verdict(event.id, problem);
    prev = event.hash;
  }
  if (published !== null && !chain.some((e) => e.hash === published)) {
    return verdict(head?.id ?? "the empty chain", `no event has the published head ${published}`);
  }
  return verdict(null, null);
}

/** The verdict in one or two plain sentences, as `barid audit verify` words it. */
export function verdictText(v: Verdict): string {
  if (!v.ok) return `The chain breaks at ${String(v.firstBad)}: ${String(v.problem)}.`;
  const head = v.head ? `Head ${v.head.id}, ${v.head.hash.slice(0, 19)}…` : "The chain is empty.";
  if (v.published === null) return `${String(v.events)} events hold together. ${head} The store published no head to compare with.`;
  const later = v.after === 0 ? "ends at the published head" : `ends ${String(v.after)} ${v.after === 1 ? "event" : "events"} after the published head, made in this browser`;
  return `${String(v.events)} events hold together. ${head} The built chain ${later}.`;
}

export interface LedgerFile {
  name: string;
  text: string;
}

/**
 * The ledger as a file of lines: a first line with the site and the check's result, then one line per event, oldest
 * first, with the keys the committed decisions clone gives a `LedgerEvent` (in its order, `at` as text).
 */
export function ledgerFile(site: string, chain: readonly ChainEvent[], verdict: Verdict, exportedAt: Date): LedgerFile {
  const header = {
    barid_ledger: 1,
    site,
    exported_at: exportedAt.toISOString().replace(/\.\d{3}Z$/, "Z"),
    verification: {
      ok: verdict.ok,
      events: verdict.events,
      head: verdict.head?.hash ?? null,
      published: verdict.published,
      first_bad: verdict.firstBad,
      problem: verdict.problem,
    },
  };
  const lines = chain.map((e) =>
    JSON.stringify({ at: e.at, hash: e.hash, id: e.id, kind: e.kind, payload_json: e.payload_json, prev_hash: e.prev_hash, seq: e.seq, subject: e.subject }),
  );
  return { name: `barid-ledger-${site}-${String(verdict.head?.seq ?? 0)}.jsonl`, text: [JSON.stringify(header), ...lines].join("\n") + "\n" };
}
