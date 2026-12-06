/**
 * When a 3D view starts its scene: after the screen it sits on is ready, at the browser's next idle moment.
 *
 * A screen marks itself ready (`data-ready` on the app root) once its figures are drawn from the store. The scene waits
 * for that, so the cards, lists and controls never queue behind it: where WebGL runs on the processor, a scene's first
 * frame takes a second or more and competes with the store's worker for the same cores. A screen that never becomes
 * ready (an error state) still gets its scene after `LONGEST_WAIT_MS`.
 */
const LONGEST_WAIT_MS = 20_000;
/** An idle moment comes within this long even on a busy page. */
const IDLE_TIMEOUT_MS = 500;

function onIdle(run: () => void): () => void {
  if (typeof window.requestIdleCallback === "function") {
    const id = window.requestIdleCallback(run, { timeout: IDLE_TIMEOUT_MS });
    return () => {
      window.cancelIdleCallback(id);
    };
  }
  const id = window.setTimeout(run, 0);
  return () => {
    window.clearTimeout(id);
  };
}

/** Calls `start` once, when the screen is ready and the browser is idle; returns a cancel function. */
export function whenScreenReady(start: () => void): () => void {
  const root = document.getElementById("root");
  let cancelIdle: (() => void) | null = null;
  let timer = 0;
  const ready = () => !root || root.dataset.ready === "true";
  const observer = new MutationObserver(() => {
    if (ready()) go();
  });
  function go() {
    if (cancelIdle) return;
    observer.disconnect();
    window.clearTimeout(timer);
    cancelIdle = onIdle(start);
  }
  if (ready()) go();
  else if (root) {
    observer.observe(root, { attributes: true, attributeFilter: ["data-ready"] });
    timer = window.setTimeout(go, LONGEST_WAIT_MS);
  }
  return () => {
    observer.disconnect();
    window.clearTimeout(timer);
    cancelIdle?.();
    cancelIdle = () => undefined;
  };
}
