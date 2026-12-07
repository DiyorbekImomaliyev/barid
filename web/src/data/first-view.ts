/**
 * The first view: the answers the export computed for the catalogue runs each screen makes before it is ready
 * (`first-view.json`, written by `barid.export.first_view` for the runs listed in `queries/first-view.json`), so a
 * screen draws at once while the visitor's copy opens. The copy then runs each answer shown again and compares the
 * digests (`commands.ts`).
 *
 * They are used only when that is safe: the file was written for the bundle the page loaded, and this browser's copy of
 * that bundle holds no command of the visitor's (an approval, a dismissal or a note changes what the inbox and other
 * reads return), which the copy's record says before the engine starts (`relate/opfs.ts`). Otherwise, or when anything
 * here cannot be read, every run waits for the copy, as it would without the file.
 */
import { stableStringify } from "@/data/cache";
import { bundleFile } from "@/data/fields/bundle";
import { copyNames } from "@/relate/protocol";
import type { Manifest, Row, RunResult } from "@/relate/types";

export const FIRST_VIEW_FORMAT = 1;

/** One run as the export answered it: the query, its parameters, and the rows with their digest. */
export interface FirstViewAnswer {
  query: string;
  params: Record<string, unknown>;
  columns: string[];
  rows: Row[];
  digest: string;
}

interface FirstViewFile {
  format: number;
  /** The digest of the bundle the answers were computed on (`manifest.digest`). */
  bundle: string;
  answers: FirstViewAnswer[];
}

/** The key of a run: its query and its parameters as canonical JSON. */
export function runKey(query: string, params: Record<string, unknown>): string {
  return `${query} ${stableStringify(params)}`;
}

/** A first-view answer as the screens read a run; `origin` says it is the export's, until the copy has checked it. */
export function answerRun(answer: FirstViewAnswer): RunResult {
  return { id: answer.query, columns: answer.columns, rows: answer.rows, digest: answer.digest, ms: 0, origin: "export" };
}

const views = new Map<string, Promise<ReadonlyMap<string, FirstViewAnswer> | null>>();

/** A site's first-view answers by run, or null when they may not be used; read once per page. */
export function firstView(site: string): Promise<ReadonlyMap<string, FirstViewAnswer> | null> {
  let view = views.get(site);
  if (!view) {
    view = load(site).catch(() => null);
    views.set(site, view);
  }
  return view;
}

async function load(site: string): Promise<ReadonlyMap<string, FirstViewAnswer> | null> {
  const manifest = (await bundleFile("manifest.json", site)) as Manifest;
  const name = manifest.files.first_view;
  if (!name || !(await copyIsTheBundle(site))) return null;
  const file = (await bundleFile(name, site)) as FirstViewFile;
  if (file.format !== FIRST_VIEW_FORMAT || file.bundle !== manifest.digest) return null;
  return new Map(file.answers.map((a) => [runKey(a.query, a.params), a]));
}

/**
 * Whether the copy this browser keeps of the site will answer as the bundle does: none kept yet (it is made from the
 * bundle), or one whose record says no command was applied to it. A record that does not say, or cannot be read, is
 * a no; a browser without the origin-private file system keeps no copy between visits.
 */
async function copyIsTheBundle(site: string): Promise<boolean> {
  let root: FileSystemDirectoryHandle;
  try {
    root = await navigator.storage.getDirectory();
  } catch {
    return true;
  }
  let text: string;
  try {
    text = await (await (await root.getFileHandle(copyNames(site).record)).getFile()).text();
  } catch (err) {
    return err instanceof DOMException && err.name === "NotFoundError";
  }
  try {
    // Never changed: as the bundle, or made again from it when it was made from an earlier one.
    return (JSON.parse(text) as { changed?: unknown }).changed === false;
  } catch {
    return false;
  }
}
