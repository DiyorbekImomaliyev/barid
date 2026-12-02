/**
 * Barid's hybrid search, as `barid.agent.search` ranks it: the words of a query and their character trigrams, fused
 * by reciprocal rank. The agent's `search` tool and this panel give the same hits in the same order for the same
 * corpus; `search.test.ts` holds this port to the fixture Python writes (`scripts/search_parity.py`).
 *
 * - **Words**: BM25 over terms split the way Relate's full-text index splits them (lowercased runs of letters and
 *   digits; no stemming, no stop words).
 * - **Vector**: cosine similarity of 384-dimension vectors made by hashing each lowercased word and its character
 *   trigrams (BLAKE2b, 8 bytes), the kind of embedder Relate's hybrid-recall recipe calls `hash-384`. It measures
 *   shared words and word pieces, not meaning, so "chillers" finds "chiller" and "1108" finds "Z1108".
 * - **Fusion**: each entry earns `1 / (60 + rank)` from each list it is in, ranks counted from 1; equal scores order
 *   by id.
 *
 * The corpus is the rows of the catalogue query `agent_search_corpus`, read from the visitor's copy of the graph.
 * Each row also carries the building trade's words for its label, so "fan coil" finds an FCU whose own text says
 * only "FCU". Its vector is made of its name (title, id and those words); BM25 reads all its words.
 */

export const DIMENSIONS = 384;
/** Relate's default fusion constant: one list's first place does not outweigh the other list. */
export const RRF_CONSTANT = 60;
/** How many entries of each list take part in the fusion. */
const DEPTH = 50;
/** BM25's term-frequency saturation and length normalisation, as Lucene and Neo4j's full-text index use. */
const K1 = 1.2;
const B = 0.75;

/** What people in the building trade call each kind of node, added to its entry's words. */
export const TRADE_WORDS: Readonly<Record<string, string>> = {
  AHU: "air handling unit air handler AHU",
  FCU: "fan coil unit FCU",
  VAV: "variable air volume box VAV terminal",
  MAU: "makeup air unit fresh air unit MAU",
  ETS: "energy transfer station ETS district cooling heat exchanger",
  CoolingPlant: "district cooling plant chiller plant",
  ThermalStorage: "thermal energy storage tank TES",
  Collection: "chilled water riser",
  GuestRoom: "guest room hotel room",
  Room: "room space",
  Fault: "finding fault",
  Rule: "rule check",
  InboxItem: "card",
};

export const SEARCH_KINDS = ["card", "equipment", "finding", "room", "rule"] as const;
export type SearchKind = (typeof SEARCH_KINDS)[number];

const TERM = /[\p{L}\p{N}]+/gu;

/** Lowercased runs of letters and digits: how Relate's full-text index splits text. */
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

/** Reciprocal rank fusion: each id earns `1 / (60 + rank)` from each list, ranks from 1. */
export function fuse(lists: readonly (readonly string[])[]): Map<string, number> {
  const scores = new Map<string, number>();
  for (const ranked of lists) ranked.forEach((key, i) => scores.set(key, (scores.get(key) ?? 0) + 1 / (RRF_CONSTANT + i + 1)));
  return scores;
}

// --- The index -------------------------------------------------------------------------------------------------

/** One searchable entry; `name`, when given, is what its vector is made of, so a long text does not dilute it. */
export interface SearchDocument {
  kind: string;
  id: string;
  label: string;
  title: string;
  text: string;
  name: string | null;
}

/** A corpus value as Python's f-string prints it: the corpus holds only text, and a missing value reads "None". */
const said = (value: unknown): string => (typeof value === "string" ? value : value === null || value === undefined ? "None" : JSON.stringify(value));

/** A row of `agent_search_corpus` as an entry: the trade's words for its label join its words and its name. */
export function documentOf(row: Readonly<Record<string, unknown>>): SearchDocument {
  const label = row.label === null || row.label === undefined || row.label === "" ? "" : said(row.label);
  const title = said(row.title);
  const id = said(row.id);
  const trade = TRADE_WORDS[label] ?? "";
  return { kind: said(row.kind), id, label, title, text: `${said(row.text)} ${trade}`.trim(), name: `${title} ${id} ${trade}`.trim() };
}

/** One fused result, with its place in each list (null when the list did not return it). */
export interface SearchHit {
  kind: string;
  id: string;
  label: string;
  title: string;
  rrf: number;
  wordsRank: number | null;
  vectorRank: number | null;
}

const byScoreThenId = (a: [number, string], b: [number, string]) => b[0] - a[0] || (a[1] < b[1] ? -1 : a[1] > b[1] ? 1 : 0);

/** BM25 postings and hash-384 vectors over a fixed set of entries, built once; a query touches only what it shares. */
export class SearchIndex {
  readonly documents: readonly SearchDocument[];
  private readonly postings = new Map<string, [number, number][]>();
  private readonly lengths: number[] = [];
  private readonly vectors = new Map<number, [number, number][]>();
  private readonly mean: number;

  constructor(documents: readonly SearchDocument[]) {
    this.documents = [...documents].sort((a, b) => (a.kind < b.kind ? -1 : a.kind > b.kind ? 1 : a.id < b.id ? -1 : a.id > b.id ? 1 : 0));
    this.documents.forEach((doc, n) => {
      const counts = new Map<string, number>();
      for (const term of terms(doc.text)) counts.set(term, (counts.get(term) ?? 0) + 1);
      let length = 0;
      for (const [term, tf] of counts) {
        length += tf;
        const list = this.postings.get(term);
        if (list) list.push([n, tf]);
        else this.postings.set(term, [[n, tf]]);
      }
      this.lengths.push(length);
      for (const [bucket, value] of sparse(doc.name ?? doc.text)) {
        const list = this.vectors.get(bucket);
        if (list) list.push([n, value]);
        else this.vectors.set(bucket, [[n, value]]);
      }
    });
    const total = this.lengths.reduce((s, x) => s + x, 0);
    this.mean = this.documents.length ? total / this.documents.length : 1;
  }

  private ranked(scores: Map<number, number>, kinds: ReadonlySet<string> | null, depth: number): string[] {
    const kept: [number, string][] = [];
    for (const [n, score] of scores) {
      const doc = this.documents[n];
      if (doc && score > 0 && (!kinds || kinds.has(doc.kind))) kept.push([score, doc.id]);
    }
    return kept
      .sort(byScoreThenId)
      .slice(0, depth)
      .map(([, id]) => id);
  }

  /** Entry ids by BM25 score for the query's terms, best first; ones with no term are left out. */
  words(text: string, kinds: ReadonlySet<string> | null = null, depth = DEPTH): string[] {
    const n = this.documents.length;
    const scores = new Map<number, number>();
    for (const term of new Set(terms(text))) {
      const postings = this.postings.get(term) ?? [];
      const idf = Math.log(1 + (n - postings.length + 0.5) / (postings.length + 0.5));
      for (const [doc, tf] of postings) {
        const norm = tf + K1 * (1 - B + (B * (this.lengths[doc] ?? 0)) / this.mean);
        scores.set(doc, (scores.get(doc) ?? 0) + (idf * tf * (K1 + 1)) / norm);
      }
    }
    return this.ranked(scores, kinds, depth);
  }

  /** Entry ids by cosine similarity to the hash-384 vector of the query, best first, above zero. */
  vector(text: string, kinds: ReadonlySet<string> | null = null, depth = DEPTH): string[] {
    const scores = new Map<number, number>();
    for (const [bucket, weight] of sparse(text)) {
      for (const [doc, value] of this.vectors.get(bucket) ?? []) scores.set(doc, (scores.get(doc) ?? 0) + weight * value);
    }
    return this.ranked(scores, kinds, depth);
  }

  /** The best `limit` entries for `text` by reciprocal rank fusion of the two lists. */
  search(text: string, kinds: readonly string[] | null = null, limit = 10): SearchHit[] {
    const allowed = kinds ? new Set(kinds) : null;
    const words = this.words(text, allowed);
    const vector = this.vector(text, allowed);
    const fused = fuse([words, vector]);
    const byId = new Map(this.documents.map((d) => [d.id, d]));
    return [...fused]
      .map(([id, score]): [number, string] => [score, id])
      .sort(byScoreThenId)
      .slice(0, limit)
      .flatMap(([rrf, id]) => {
        const doc = byId.get(id);
        if (!doc) return [];
        const w = words.indexOf(id);
        const r = vector.indexOf(id);
        return [{ kind: doc.kind, id, label: doc.label, title: doc.title, rrf, wordsRank: w < 0 ? null : w + 1, vectorRank: r < 0 ? null : r + 1 }];
      });
  }
}
