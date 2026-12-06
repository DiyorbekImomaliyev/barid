/**
 * What the browser does for a search, as `barid.agent.search` does it: the one step Relate cannot take. The search
 * itself runs in Relate on the visitor's copy: the catalogue query `agent_search` reads the full-text index over the
 * search entries' words and the vector index over their embeddings, adds the words of notes, and fuses the lists by
 * reciprocal rank, in one statement. Relate 1.4 stores and searches vectors but makes none, so the words a person
 * types become the statement's parameters here: their terms, and their hash-384 vector (each lowercased word and each
 * character trigram of ` word ` hashed with BLAKE2b to a signed bucket of 384, scaled to unit length, to six places).
 * `search.test.ts` holds this file to the fixture Python writes (`scripts/search_parity.py`): the same parameters,
 * and the same rows from the same statement.
 */

export const DIMENSIONS = 384;
/** A vector's precision: what a bundle carries, so the store and the visitor's copy score alike. */
const VECTOR_DECIMALS = 6;

/** What a hit can be: an entry's kind, or a note. */
export const SEARCH_KINDS = ["card", "equipment", "finding", "note", "room", "rule"] as const;
export type SearchKind = (typeof SEARCH_KINDS)[number];

const TERM = /[\p{L}\p{N}]+/gu;

/**
 * Lowercased runs of letters and digits: how Relate's full-text index splits text. Joined by spaces they are the words
 * a full-text search is given, so no quote, bracket or operator a person types can make it fail.
 */
export function terms(text: string): string[] {
  return text.toLowerCase().match(TERM) ?? [];
}

// --- BLAKE2b with an 8-byte digest (RFC 7693), on 32-bit halves ---------------------------------------------------

const IV = new Uint32Array([
  0xf3bcc908, 0x6a09e667, 0x84caa73b, 0xbb67ae85, 0xfe94f82b, 0x3c6ef372, 0x5f1d36f1, 0xa54ff53a, 0xade682d1, 0x510e527f, 0x2b3e6c1f,
  0x9b05688c, 0xfb41bd6b, 0x1f83d9ab, 0x137e2179, 0x5be0cd19,
]);

// prettier-ignore
const SIGMA = [
  0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 14, 10, 4, 8, 9, 15, 13, 6, 1, 12, 0, 2, 11, 7, 5, 3,
  11, 8, 12, 0, 5, 2, 15, 13, 10, 14, 3, 6, 7, 1, 9, 4, 7, 9, 3, 1, 13, 12, 11, 14, 2, 6, 5, 10, 4, 0, 15, 8,
  9, 0, 5, 7, 2, 4, 10, 15, 14, 1, 11, 12, 6, 8, 3, 13, 2, 12, 6, 10, 0, 11, 8, 3, 4, 13, 7, 5, 15, 14, 1, 9,
  12, 5, 1, 15, 14, 13, 4, 10, 0, 7, 6, 3, 9, 2, 8, 11, 13, 11, 7, 14, 12, 1, 3, 9, 5, 0, 15, 4, 8, 6, 2, 10,
  6, 15, 14, 9, 11, 3, 0, 8, 12, 2, 13, 7, 1, 4, 10, 5, 10, 2, 8, 4, 7, 6, 1, 5, 15, 11, 9, 14, 3, 12, 13, 0,
  0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 14, 10, 4, 8, 9, 15, 13, 6, 1, 12, 0, 2, 11, 7, 5, 3,
].map((x) => x * 2);

const v = new Uint32Array(32);
const m = new Uint32Array(32);

/** v[a] += v[b], as 64-bit words held as (low, high) pairs. */
function add64(a: number, b: number) {
  const lo = (v[a] ?? 0) + (v[b] ?? 0);
  v[a] = lo;
  v[a + 1] = (v[a + 1] ?? 0) + (v[b + 1] ?? 0) + (lo >= 0x100000000 ? 1 : 0);
}

/** v[a] += m[x]. */
function add64m(a: number, x: number) {
  const lo = (v[a] ?? 0) + (m[x] ?? 0);
  v[a] = lo;
  v[a + 1] = (v[a + 1] ?? 0) + (m[x + 1] ?? 0) + (lo >= 0x100000000 ? 1 : 0);
}

/** The mixing function G on words a, b, c, d with message words x and y. */
function mix(a: number, b: number, c: number, d: number, x: number, y: number) {
  add64(a, b);
  add64m(a, x);
  let lo = (v[d] ?? 0) ^ (v[a] ?? 0);
  let hi = (v[d + 1] ?? 0) ^ (v[a + 1] ?? 0);
  v[d] = hi;
  v[d + 1] = lo;
  add64(c, d);
  lo = (v[b] ?? 0) ^ (v[c] ?? 0);
  hi = (v[b + 1] ?? 0) ^ (v[c + 1] ?? 0);
  v[b] = (lo >>> 24) ^ (hi << 8);
  v[b + 1] = (hi >>> 24) ^ (lo << 8);
  add64(a, b);
  add64m(a, y);
  lo = (v[d] ?? 0) ^ (v[a] ?? 0);
  hi = (v[d + 1] ?? 0) ^ (v[a + 1] ?? 0);
  v[d] = (lo >>> 16) ^ (hi << 16);
  v[d + 1] = (hi >>> 16) ^ (lo << 16);
  add64(c, d);
  lo = (v[b] ?? 0) ^ (v[c] ?? 0);
  hi = (v[b + 1] ?? 0) ^ (v[c + 1] ?? 0);
  v[b] = (hi >>> 31) ^ (lo << 1);
  v[b + 1] = (lo >>> 31) ^ (hi << 1);
}

function compress(h: Uint32Array, block: Uint8Array, counter: number, last: boolean) {
  for (let i = 0; i < 16; i++) {
    v[i] = h[i] ?? 0;
    v[i + 16] = IV[i] ?? 0;
  }
  v[24] = (v[24] ?? 0) ^ counter;
  v[25] = (v[25] ?? 0) ^ Math.floor(counter / 0x100000000);
  if (last) {
    v[28] = ~(v[28] ?? 0);
    v[29] = ~(v[29] ?? 0);
  }
  for (let i = 0; i < 32; i++) {
    const at = i * 4;
    m[i] = (block[at] ?? 0) ^ ((block[at + 1] ?? 0) << 8) ^ ((block[at + 2] ?? 0) << 16) ^ ((block[at + 3] ?? 0) << 24);
  }
  for (let round = 0; round < 12; round++) {
    const s = round * 16;
    const at = (k: number) => SIGMA[s + k] ?? 0;
    mix(0, 8, 16, 24, at(0), at(1));
    mix(2, 10, 18, 26, at(2), at(3));
    mix(4, 12, 20, 28, at(4), at(5));
    mix(6, 14, 22, 30, at(6), at(7));
    mix(0, 10, 20, 30, at(8), at(9));
    mix(2, 12, 22, 24, at(10), at(11));
    mix(4, 14, 16, 26, at(12), at(13));
    mix(6, 8, 18, 28, at(14), at(15));
  }
  for (let i = 0; i < 16; i++) h[i] = (h[i] ?? 0) ^ (v[i] ?? 0) ^ (v[i + 16] ?? 0);
}

const encoder = new TextEncoder();
const swap = (x: number) => (((x & 0xff) << 24) | ((x & 0xff00) << 8) | ((x >>> 8) & 0xff00) | (x >>> 24)) >>> 0;

/** The 8-byte BLAKE2b digest of `text` (UTF-8, no key), as its two big-endian 32-bit halves. */
export function blake2b64(text: string): [hi: number, lo: number] {
  const bytes = encoder.encode(text);
  const h = IV.slice();
  // Parameter block: digest length 8, no key, fan-out and depth 1.
  h[0] = (h[0] ?? 0) ^ 0x01010008;
  const block = new Uint8Array(128);
  let counter = 0;
  let filled = 0;
  for (const byte of bytes) {
    if (filled === 128) {
      counter += 128;
      compress(h, block, counter, false);
      filled = 0;
    }
    block[filled++] = byte;
  }
  counter += filled;
  block.fill(0, filled);
  compress(h, block, counter, true);
  // The digest is the state's first 8 bytes, little-endian words; Python reads them as one big-endian integer.
  return [swap(h[0]), swap(h[1] ?? 0)];
}

const buckets = new Map<string, [number, number]>();

/** The bucket of a feature and its sign: the 64-bit hash modulo 384, and its top bit (set: +1). */
export function bucketOf(feature: string): [index: number, sign: number] {
  let hit = buckets.get(feature);
  if (!hit) {
    const [hi, lo] = blake2b64(feature);
    // (hi * 2^32 + lo) mod 384, with 2^32 mod 384 = 256, in exact integer steps.
    hit = [(((hi % DIMENSIONS) * 256) % DIMENSIONS + (lo % DIMENSIONS)) % DIMENSIONS, hi >>> 31 ? 1 : -1];
    buckets.set(feature, hit);
  }
  return hit;
}

function wordFeatures(word: string): [number, number][] {
  const padded = Array.from(` ${word} `);
  const features = [`w:${word}`];
  for (let i = 0; i < padded.length - 2; i++) features.push(`t:${padded.slice(i, i + 3).join("")}`);
  return features.map(bucketOf);
}

/** The unit-length hash-384 vector of `text` as its non-zero buckets, in the order they were first met. */
export function sparse(text: string): Map<number, number> {
  const vector = new Map<number, number>();
  for (const word of terms(text)) {
    for (const [index, sign] of wordFeatures(word)) vector.set(index, (vector.get(index) ?? 0) + sign);
  }
  let squares = 0;
  for (const x of vector.values()) squares += x * x;
  const norm = Math.sqrt(squares);
  const unit = new Map<number, number>();
  if (!norm) return unit;
  for (const [index, x] of vector) if (x) unit.set(index, x / norm);
  return unit;
}

/**
 * The hash-384 vector of `text`, dense and to six places; zero for no words. `toFixed` rounds the exact value of the
 * double, as Python's `round` does; the two differ only on an exact half, which a unit vector of fewer than 16,384
 * word features cannot hold.
 */
export function embed(text: string): number[] {
  const vector = new Array<number>(DIMENSIONS).fill(0);
  for (const [index, x] of sparse(text)) vector[index] = Number(x.toFixed(VECTOR_DECIMALS)) || 0;
  return vector;
}

/** The parameters of `agent_search` for what a person typed: its words, their vector, the kinds wanted, how many. */
export function searchParams(text: string, kinds: readonly SearchKind[] | null, limit: number) {
  return { text: terms(text).join(" "), vector: embed(text), kinds: [...(kinds ?? SEARCH_KINDS)].sort(), limit };
}

/** One hit of `agent_search`: what it is, each list's rank and score, and where it is. */
export interface SearchHit {
  kind: string;
  id: string;
  label: string;
  title: string;
  rrf: number;
  wordsRank: number | null;
  vectorRank: number | null;
  wordsScore: number | null;
  vectorScore: number | null;
  building: string | null;
  floor: string | null;
  servedBy: string[];
  /** The node a card's finding, a finding or a note is about. */
  about: string | null;
}

const str = (v: unknown): string | null => (typeof v === "string" ? v : null);
const num = (v: unknown): number | null => (typeof v === "number" && Number.isFinite(v) ? v : null);

/** A row of `agent_search` as a hit. */
export function hitOf(row: Readonly<Record<string, unknown>>): SearchHit {
  return {
    kind: str(row.kind) ?? "",
    id: str(row.id) ?? "",
    label: str(row.label) ?? "",
    title: str(row.title) ?? str(row.id) ?? "",
    rrf: num(row.rrf) ?? 0,
    wordsRank: num(row.words_rank),
    vectorRank: num(row.vector_rank),
    wordsScore: num(row.words_score),
    vectorScore: num(row.vector_score),
    building: str(row.building),
    floor: str(row.floor),
    servedBy: Array.isArray(row.served_by) ? row.served_by.filter((x): x is string => typeof x === "string") : [],
    about: str(row.about),
  };
}

/** How many of the words of `query` `text` holds: a recorded question is offered when it shares one. */
export function sharedWords(query: string, text: string): number {
  const held = new Set(terms(text));
  return new Set(terms(query).filter((t) => held.has(t))).size;
}
