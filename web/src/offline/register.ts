/**
 * Register the service worker (`offline/sw.ts`, built as `sw.js`) in a production build only: `npm run dev` never runs
 * it, so the dev server is never served from a stale cache.
 *
 * It registers once the first screen has drawn its figures (`#root[data-ready=true]`), so caching the shell never
 * competes with the first screen. Then the page tells the worker what it loaded before the worker controlled it, the
 * worker caches that and each opened bundle whole, and `<html data-offline="ready">` says the page would open again
 * with no network: the browser test waits on it.
 */

const READY_WAIT_MS = 20_000;

function whenReady(): Promise<void> {
  return new Promise((resolve) => {
    const root = document.getElementById("root");
    if (!root || root.dataset.ready === "true") {
      resolve();
      return;
    }
    const done = () => {
      observer.disconnect();
      clearTimeout(timer);
      resolve();
    };
    const observer = new MutationObserver(() => {
      if (root.dataset.ready === "true") done();
    });
    const timer = setTimeout(done, READY_WAIT_MS);
    observer.observe(root, { attributes: true, attributeFilter: ["data-ready"] });
  });
}

/** Ask the controlling worker to cache what this page loaded; resolves with whether it did. */
function cacheVisit(worker: ServiceWorker): Promise<boolean> {
  const urls = performance.getEntriesByType("resource").map((entry) => entry.name);
  return new Promise((resolve) => {
    const channel = new MessageChannel();
    channel.port1.onmessage = ({ data }: MessageEvent<{ cached?: boolean }>) => {
      resolve(data.cached === true);
    };
    worker.postMessage({ type: "barid-visit", urls }, [channel.port2]);
  });
}

async function register(): Promise<void> {
  await whenReady();
  const registration = await navigator.serviceWorker.register(new URL("sw.js", document.baseURI), { scope: "./" });
  await navigator.serviceWorker.ready;
  const worker = navigator.serviceWorker.controller ?? registration.active;
  if (worker && (await cacheVisit(worker))) document.documentElement.dataset.offline = "ready";
}

/** Start the service worker in a production build; a browser without service workers simply works online. */
export function registerOffline(): void {
  if (!import.meta.env.PROD || !("serviceWorker" in navigator)) return;
  // Working offline is an extra: a failure to register leaves the app as it is, online.
  register().catch(() => undefined);
}
