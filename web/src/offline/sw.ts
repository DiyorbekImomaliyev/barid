/**
 * Barid's service worker: after one visit the app opens, and its queries run on the visitor's copy, with no network.
 *
 * - **The shell** (`index.html`, every hashed script, style, font and the Relate engine's `.wasm`, the icon and the web
 *   app manifest) is cached when the worker installs, in `barid-shell-<build>`. The build writes the list and the
 *   build's id into this file (`offline/build.ts`), so a new deployment installs a new worker and a new cache; once no
 *   page of the old version is open, the new worker activates and deletes every other shell cache, so versions never
 *   mix. `index.html` is fetched network first, with the cache as fallback; hashed files are cache first.
 * - **The bundles the visitor opened** (`data/<site>/…`) are cached per site and per bundle fingerprint, in
 *   `barid-data-<site>-<digest>`. A bundle's `manifest.json` is fetched network first; when its digest changes, the
 *   site's older caches are deleted, and every other file of the bundle is cache first under the new digest. On each
 *   navigation the manifests of the bundles already cached are checked first, so a page never reads a file of one
 *   bundle version beside a file of another.
 * - The page tells the worker what it loaded before the worker controlled it (`offline/register.ts`); the worker
 *   caches those files and each opened bundle whole, then answers, and the page marks itself ready to go offline.
 *
 * Only this origin is cached; a request to any other origin passes through untouched (the page makes none, except the
 * Live screen's to a live store on this machine, which is never cached).
 */

/** Written by the build: `{"build": "<id>", "shell": ["index.html", "assets/…", …]}`, paths relative to the scope. */
const BUILT = "__BARID_SW_MANIFEST__";

// --- The parts of the service worker scope used here (the app compiles against the DOM lib) ------------------------

interface ExtendableEvent extends Event {
  waitUntil(promise: Promise<unknown>): void;
}
interface FetchEvent extends ExtendableEvent {
  readonly request: Request;
  respondWith(response: Promise<Response>): void;
}
interface MessageEventLike extends ExtendableEvent {
  readonly data: unknown;
  readonly ports: readonly MessagePort[];
}
interface Scope {
  readonly registration: { readonly scope: string };
  readonly clients: { claim(): Promise<void> };
  addEventListener(type: "install" | "activate", listener: (event: ExtendableEvent) => void): void;
  addEventListener(type: "fetch", listener: (event: FetchEvent) => void): void;
  addEventListener(type: "message", listener: (event: MessageEventLike) => void): void;
}

const sw = self as unknown as Scope;
const { build, shell } = JSON.parse(BUILT) as { build: string; shell: string[] };
const SCOPE = new URL(sw.registration.scope);
const SHELL = `barid-shell-${build}`;
const MANIFESTS = "barid-manifests";
const DATA = "barid-data-";
/** How long a network-first read waits before it answers from the cache. */
const NETWORK_MS = 4_000;

const inScope = (url: URL) => url.origin === SCOPE.origin && url.pathname.startsWith(SCOPE.pathname);
const relative = (url: URL) => url.pathname.slice(SCOPE.pathname.length);

/** `data/<site>/<file>` → its site and file; null for any other path. */
function dataPath(url: URL): { site: string; file: string } | null {
  const m = /^data\/([A-Za-z0-9_-]+)\/([^/]+)$/.exec(relative(url));
  return m?.[1] && m[2] ? { site: m[1], file: m[2] } : null;
}

const dataCache = (site: string, digest: string) => `${DATA}${site}-${digest.replace(/^sha256:/, "").slice(0, 16)}`;

async function fromNetwork(request: Request | string, timeoutMs = NETWORK_MS): Promise<Response> {
  return fetch(request, { signal: AbortSignal.timeout(timeoutMs) });
}

// Every lookup ignores `Vary`: a module script asks with an `Origin` header, the install did not, and a static file
// of this origin is the same answer to both.

/** Keep a copy of a good answer from this origin. */
async function keep(cacheName: string, key: Request | string, response: Response): Promise<void> {
  if (response.ok && response.type === "basic") await (await caches.open(cacheName)).put(key, response.clone());
}

// --- Bundles: one cache per site and bundle fingerprint -------------------------------------------------------------

/** The bundle version each site's files are read from, as its manifest last said. */
const digests = new Map<string, string>();

async function digestOf(response: Response): Promise<string | null> {
  try {
    const digest = ((await response.clone().json()) as { digest?: unknown }).digest;
    return typeof digest === "string" ? digest : null;
  } catch {
    return null;
  }
}

/** Record a site's bundle version, and delete the caches of its other versions. */
async function settle(site: string, digest: string): Promise<void> {
  if (digests.get(site) === digest) return;
  digests.set(site, digest);
  const keepName = dataCache(site, digest);
  const prefix = `${DATA}${site}-`;
  for (const name of await caches.keys()) {
    if (name.startsWith(prefix) && name !== keepName) await caches.delete(name);
  }
}

/** A manifest, network first: a new digest replaces the site's older cache. */
async function manifest(site: string, request: Request | string): Promise<Response> {
  try {
    const response = await fromNetwork(request);
    if (response.ok) {
      await keep(MANIFESTS, request, response);
      const digest = await digestOf(response);
      if (digest) await settle(site, digest);
    }
    return response;
  } catch (error) {
    const cached = await caches.match(request, { ignoreVary: true, cacheName: MANIFESTS });
    if (!cached) throw error;
    const digest = await digestOf(cached);
    if (digest && !digests.has(site)) digests.set(site, digest);
    return cached;
  }
}

/** The bundle version a site's files are read from: as last seen, else the cached manifest, else the network's. */
async function siteDigest(site: string): Promise<string | null> {
  const known = digests.get(site);
  if (known) return known;
  const url = new URL(`data/${site}/manifest.json`, SCOPE).href;
  const cached = await caches.match(url, { ignoreVary: true, cacheName: MANIFESTS });
  const response = cached ?? (await manifest(site, url).catch(() => null));
  const digest = response ? await digestOf(response) : null;
  if (digest && !digests.has(site)) digests.set(site, digest);
  return digest;
}

/** Before a page reads any bundle file, the manifests of the bundles already cached are checked once. */
let checked: Promise<unknown> = Promise.resolve();

/** A bundle file, cache first under its site's current version. */
async function bundleFile(site: string, request: Request | string): Promise<Response> {
  await checked;
  const digest = await siteDigest(site);
  if (!digest) return fetch(request);
  const name = dataCache(site, digest);
  const cached = await caches.match(request, { ignoreVary: true, cacheName: name });
  if (cached) return cached;
  const response = await fetch(request);
  await keep(name, request, response);
  return response;
}

async function checkManifests(): Promise<void> {
  const sites = new Set<string>();
  for (const name of await caches.keys()) {
    const m = /^barid-data-(.+)-[0-9a-f]{16}$/.exec(name);
    if (m?.[1]) sites.add(m[1]);
  }
  await Promise.all([...sites].map((site) => manifest(site, new URL(`data/${site}/manifest.json`, SCOPE).href).catch(() => undefined)));
}

// --- The shell ------------------------------------------------------------------------------------------------------

async function page(request: Request): Promise<Response> {
  try {
    const response = await fromNetwork(request);
    await keep(SHELL, SCOPE.href, response);
    return response;
  } catch (error) {
    const cached = await caches.match(SCOPE.href, { ignoreVary: true, cacheName: SHELL });
    if (!cached) throw error;
    return cached;
  }
}

async function shellFile(request: Request): Promise<Response> {
  const cached = await caches.match(request, { ignoreVary: true, cacheName: SHELL });
  if (cached) return cached;
  const response = await fetch(request);
  await keep(SHELL, request, response);
  return response;
}

sw.addEventListener("install", (event) => {
  event.waitUntil(
    (async () => {
      const cache = await caches.open(SHELL);
      // Hashed files never change under their name; the rest is checked with the server once.
      await cache.addAll(shell.map((path) => new Request(new URL(path, SCOPE).href, { cache: path.startsWith("assets/") ? "default" : "no-cache" })));
      // The page itself is kept under the scope's address, the one a navigation asks for.
      const index = await caches.match(new URL("index.html", SCOPE).href, { ignoreVary: true, cacheName: SHELL });
      if (index) await cache.put(SCOPE.href, index);
    })(),
  );
});

sw.addEventListener("activate", (event) => {
  event.waitUntil(
    (async () => {
      for (const name of await caches.keys()) {
        if (name.startsWith("barid-shell-") && name !== SHELL) await caches.delete(name);
      }
      await sw.clients.claim();
    })(),
  );
});

sw.addEventListener("fetch", (event) => {
  const { request } = event;
  const url = new URL(request.url);
  if (request.method !== "GET" || !inScope(url)) return;
  if (request.mode === "navigate") {
    checked = checkManifests().catch(() => undefined);
    event.respondWith(page(request));
    return;
  }
  const data = dataPath(url);
  if (data) {
    event.respondWith(data.file === "manifest.json" ? manifest(data.site, request) : bundleFile(data.site, request));
    return;
  }
  if (relative(url).startsWith("assets/") || shell.includes(relative(url))) event.respondWith(shellFile(request));
});

/** Cache a bundle file and let its body be read to the end, so it is whole in the cache. */
async function cacheFile(site: string, file: string): Promise<void> {
  const answer = await bundleFile(site, new URL(`data/${site}/${file}`, SCOPE).href).catch(() => null);
  await answer?.arrayBuffer();
}

/**
 * The page's own first-visit loads: each opened bundle whole, and of every other listed site its manifest and
 * catalogue (a query chip prints a statement from the campus catalogue on any page). Cached, then answered.
 */
async function cacheVisit(urls: readonly string[]): Promise<void> {
  const sites = new Set<string>();
  for (const text of urls) {
    const url = new URL(text, SCOPE);
    if (!inScope(url)) continue;
    const data = dataPath(url);
    if (data) sites.add(data.site);
  }
  for (const site of sites) {
    const response = await manifest(site, new URL(`data/${site}/manifest.json`, SCOPE).href).catch(() => null);
    const files = response?.ok ? ((await response.json()) as { files?: Record<string, string> }).files : undefined;
    for (const file of Object.values(files ?? {})) await cacheFile(site, file);
  }
  const index = await fromNetwork(new URL("data/index.json", SCOPE).href).catch(() => null);
  const listed = index?.ok ? ((await index.json()) as { datasets?: { id: string; sample?: boolean }[] }).datasets : undefined;
  for (const { id } of (listed ?? []).filter((d) => !d.sample && !sites.has(d.id))) {
    const response = await manifest(id, new URL(`data/${id}/manifest.json`, SCOPE).href).catch(() => null);
    if (response?.ok) await cacheFile(id, "catalog.json");
  }
}

sw.addEventListener("message", (event) => {
  const message = event.data as { type?: unknown; urls?: unknown } | null;
  if (message?.type !== "barid-visit" || !Array.isArray(message.urls)) return;
  const urls = message.urls.filter((u): u is string => typeof u === "string");
  event.waitUntil(
    cacheVisit(urls).then(
      () => event.ports[0]?.postMessage({ build, cached: true }),
      () => event.ports[0]?.postMessage({ build, cached: false }),
    ),
  );
});
