/**
 * The build's part of working offline: emit the service worker (`offline/sw.ts`) as `sw.js` at the site's root, and
 * write into it the build's id and the list of files that make the shell, read from Vite's own output. Nothing else
 * changes: no dependency, no generated file in the source tree. Beside it, the dev server's one difference from the
 * build: it serves the page without its content security policy.
 */
import type { Plugin } from "vite";

const ENTRY = "src/offline/sw.ts";
export const SW_FILE = "sw.js";

/** Files the shell needs beside the hashed ones: the page, its icon and the web app manifest (from `public/`). */
const PUBLIC_SHELL = ["index.html", "favicon.svg", "manifest.webmanifest", "icon-192.png", "icon-512.png"];

/** FNV-1a, 32 bits, as hex: a short id that changes whenever any shell file's name (and so its content hash) does. */
export function buildId(names: readonly string[]): string {
  let hash = 0x811c9dc5;
  for (const char of [...names].sort().join("\n")) {
    hash ^= char.charCodeAt(0);
    hash = Math.imul(hash, 0x01000193) >>> 0;
  }
  return hash.toString(16).padStart(8, "0");
}

export function offlineShell(publicFiles: readonly string[] = PUBLIC_SHELL): Plugin {
  return {
    name: "barid-offline-shell",
    apply: "build",
    buildStart() {
      this.emitFile({ type: "chunk", id: ENTRY, fileName: SW_FILE });
    },
    generateBundle(_options, bundle) {
      const emitted = Object.keys(bundle).filter((name) => name !== SW_FILE && !name.endsWith(".map"));
      const shell = [...new Set([...publicFiles, ...emitted])].sort();
      const sw = bundle[SW_FILE];
      if (sw?.type !== "chunk") throw new Error(`the build has no ${SW_FILE} chunk`);
      // The page's own text counts too, when the build has written it by now: a new policy in it is a new build.
      const page = bundle["index.html"];
      const text = page?.type === "asset" ? String(page.source) : "";
      const built = JSON.stringify(JSON.stringify({ build: buildId([...shell, text]), shell }));
      const code = sw.code.replace(/(["'`])__BARID_SW_MANIFEST__\1/, built);
      if (code === sw.code) throw new Error(`${SW_FILE} has no place for the shell's list`);
      sw.code = code;
    },
  };
}

/** The policy's tag in `index.html`, which the dev server leaves out. */
export const POLICY_TAG = /\s*<meta\s+http-equiv="Content-Security-Policy"[^>]*\/>/;

/**
 * The dev server serves the page without its content security policy: Vite's dev client runs an inline script and
 * talks over a websocket. The build, the preview server and the browser tests keep it.
 */
export function devWithoutPolicy(): Plugin {
  return {
    name: "barid-dev-without-policy",
    apply: "serve",
    transformIndexHtml: (html) => html.replace(POLICY_TAG, ""),
  };
}
