/**
 * Connected mode: a live store served on this machine (`barid stores serve <folder store> --no-auth`), read over
 * Relate's HTTP Query API (`POST /db/neo4j/query/v2`) with the catalogue's own statements and typed parameters.
 *
 * Only this machine is ever asked. An address is accepted when its host is loopback (`127.0.0.1` or `localhost`) and
 * the page itself was served from this machine; anything else is refused here, before a request is made. A hosted
 * page never tries: a browser blocks a public page from reaching a private address, and it should. The address is
 * kept for the browser session only.
 */
import { checkParams } from "@/relate/catalogue";
import { rowsDigest } from "@/relate/digest";
import type { CatalogQuery, Params, Row, RunResult, WireValue } from "@/relate/types";

/** The hosts a page may poll: this machine. The page's content security policy allows exactly these. */
export const LOOPBACK_HOSTS: readonly string[] = ["127.0.0.1", "localhost"];

export const QUERY_PATH = "/db/neo4j/query/v2";

/** A live store answers in milliseconds; one that has not answered by now is not there. */
export const POLL_TIMEOUT_MS = 3_000;

const SESSION_KEY = "barid-live-address";

/** A refused address: said in the screen's words, and no request was made. */
export class AddressError extends Error {
  constructor(message: string) {
    super(message);
    this.name = "AddressError";
  }
}

/** True when the page was served from this machine (a hosted page cannot reach a live store, and does not try). */
export function servedHere(location: Pick<Location, "hostname"> = window.location): boolean {
  return LOOPBACK_HOSTS.includes(location.hostname);
}

/** The origin of a live store's address, or an AddressError: http on a loopback host with a port, nothing else. */
export function liveOrigin(text: string): URL {
  let url: URL;
  try {
    url = new URL(text.trim());
  } catch {
    throw new AddressError(`"${text}" is not an address. Give it as http://127.0.0.1:7474.`);
  }
  if (url.protocol !== "http:") throw new AddressError("Only http on this machine is asked: remote hosts and https are refused.");
  if (!LOOPBACK_HOSTS.includes(url.hostname)) throw new AddressError(`Only this machine is asked: ${url.hostname} is not 127.0.0.1 or localhost.`);
  if (url.username || url.password) throw new AddressError("The address carries no user or password: serve the store with --no-auth.");
  return new URL(url.origin);
}

/** The address kept for this session, if any. */
export function storedAddress(storage: Pick<Storage, "getItem"> = sessionStorage): string | null {
  return storage.getItem(SESSION_KEY);
}

export function storeAddress(origin: URL | null, storage: Pick<Storage, "setItem" | "removeItem"> = sessionStorage) {
  if (origin) storage.setItem(SESSION_KEY, origin.origin);
  else storage.removeItem(SESSION_KEY);
}

interface QueryApiAnswer {
  data?: { fields?: string[]; values?: WireValue[][] };
  errors?: { code?: string; message?: string }[];
}

/**
 * Run a catalogue query on a live store over the HTTP Query API: its statement and typed parameters, read-only (the
 * store is served read-only). The parameters are checked against the query before anything is sent, and the address
 * again. The result has the rows by column name, their digest and the round trip in ms.
 */
export async function runOver(origin: URL, query: CatalogQuery, params: Params, fetcher: typeof fetch = fetch): Promise<RunResult> {
  const checked = liveOrigin(origin.href);
  checkParams(query, params);
  const started = performance.now();
  const response = await fetcher(new URL(QUERY_PATH, checked), {
    method: "POST",
    headers: { "Content-Type": "application/json", Accept: "application/json" },
    body: JSON.stringify({ statement: query.statement, parameters: params }),
    credentials: "omit",
    referrerPolicy: "no-referrer",
    signal: AbortSignal.timeout(POLL_TIMEOUT_MS),
  });
  const ms = performance.now() - started;
  const answer = (await response.json()) as QueryApiAnswer;
  const failure = answer.errors?.[0];
  if (!response.ok || failure) throw new Error(failure?.message ?? `The live store answered HTTP ${String(response.status)}.`);
  const columns = answer.data?.fields ?? [];
  const rows: Row[] = (answer.data?.values ?? []).map((values) => Object.fromEntries(columns.map((c, i) => [c, values[i] ?? null])));
  return { id: query.id, columns, rows, digest: await rowsDigest(JSON.stringify({ columns, rows })), ms };
}
