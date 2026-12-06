/**
 * How the 3D views draw on this device, decided once per page.
 *
 * - "full": a graphics card draws WebGL; every view keeps its full quality.
 * - "software": WebGL runs on the processor (SwiftShader, llvmpipe, Windows' Basic Render Driver): a virtual machine, a
 *   remote desktop, a browser with hardware acceleration off, a CI runner. The views stay 3D but draw lighter: pixel
 *   ratio 1, no multisampling, no motion, one frame per change. There, a new WebGL context costs a second or more
 *   before its first frame, and every frame is read back to the processor to be shown.
 * - "flat": no WebGL, or the visitor asked for none (`?webgl=off`): the views show their 2D stand-ins.
 *
 * When the signals are unsure, the answer is "full".
 */
export type RenderMode = "full" | "software" | "flat";

/** Renderer names of WebGL implementations that run on the processor. */
const SOFTWARE_RENDERER = /swiftshader|llvmpipe|softpipe|software|basic render driver/i;

/** Renderer names that say nothing about the hardware (masked by the browser). */
const MASKED_RENDERER = /^(webkit webgl|mozilla)?$/i;

/**
 * The decision from the two signals: the unmasked renderer name, and whether the browser refuses a context that asks
 * to fail on a major performance caveat (`null` when that was not asked).
 */
export function classify(renderer: string, caveatRefused: boolean | null): "full" | "software" {
  const name = renderer.trim();
  if (SOFTWARE_RENDERER.test(name)) return "software";
  // The second signal speaks only when the name is masked: a named graphics card is never second-guessed.
  if (MASKED_RENDERER.test(name) && caveatRefused === true) return "software";
  return "full";
}

let detected: "full" | "software" | "none" | null = null;

/** Releases a probe context at once, so it never counts against the browser's limit of live contexts. */
function release(gl: WebGL2RenderingContext | null) {
  gl?.getExtension("WEBGL_lose_context")?.loseContext();
}

/** three.js draws with WebGL 2 only, so that is what the probe asks for. */
function probe(attributes?: WebGLContextAttributes): WebGL2RenderingContext | null {
  try {
    return document.createElement("canvas").getContext("webgl2", attributes);
  } catch {
    return null;
  }
}

function detect(): "full" | "software" | "none" {
  const gl = probe();
  if (!gl) return "none";
  try {
    const info = gl.getExtension("WEBGL_debug_renderer_info");
    const name = String(gl.getParameter(info ? info.UNMASKED_RENDERER_WEBGL : gl.RENDERER) ?? "");
    let refused: boolean | null = null;
    if (!SOFTWARE_RENDERER.test(name) && MASKED_RENDERER.test(name.trim())) {
      const strict = probe({ failIfMajorPerformanceCaveat: true });
      refused = strict === null;
      release(strict);
    }
    return classify(name, refused);
  } catch {
    return "full";
  } finally {
    release(gl);
  }
}

/** The visitor's choice in the URL (`?webgl=off`), read from the hash route's query or the page's own. */
function flatRequested(): boolean {
  const query = window.location.hash.split("?")[1] ?? window.location.search.slice(1);
  return new URLSearchParams(query).get("webgl") === "off";
}

/** How a 3D view mounted now should draw. The WebGL probe runs once per page; the URL is read on every call. */
export function renderMode(): RenderMode {
  if (flatRequested()) return "flat";
  detected ??= detect();
  return detected === "none" ? "flat" : detected;
}
