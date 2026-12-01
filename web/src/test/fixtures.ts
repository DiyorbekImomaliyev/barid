// A fetch that serves web/public/fixtures from disk, so the fixture source runs in tests as in the browser.
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

const dir = fileURLToPath(new URL("../../public/fixtures/", import.meta.url));

export interface FixtureFetch {
  fetch: typeof globalThis.fetch;
  /** Files requested, in order. */
  requests: string[];
}

export function fixtureFetch(serve: (file: string) => Response | Promise<Response> = fromDisk): FixtureFetch {
  const requests: string[] = [];
  const fetch = ((input: string) => {
    const file = input.split("/").at(-1) ?? "";
    requests.push(file);
    return Promise.resolve(serve(file));
  }) as typeof globalThis.fetch;
  return { fetch, requests };
}

function fromDisk(file: string): Response {
  try {
    return new Response(readFileSync(`${dir}${file}`));
  } catch {
    return new Response("not found", { status: 404 });
  }
}
