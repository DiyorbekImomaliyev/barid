import { describe, expect, it, vi } from "vitest";

import { CatalogueError } from "@/relate/catalogue";
import type { CatalogQuery } from "@/relate/types";

import { AddressError, liveOrigin, QUERY_PATH, runOver, servedHere } from "./connect";

const STATE: CatalogQuery = {
  id: "web_live_state",
  title: "How far the live twin has got",
  description: "",
  params: { site: "Site id." },
  statement: "MATCH (s:Site {id: $site})<-[:OF_SITE]-(live:LiveState) RETURN live.id AS id LIMIT 1",
  fingerprint: "",
  meta: {},
};

function answer(body: unknown, status = 200): typeof fetch {
  return vi.fn(() => Promise.resolve(new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } })));
}

describe("a live store's address", () => {
  it("is accepted on this machine only, as its origin", () => {
    expect(liveOrigin("http://127.0.0.1:7474").origin).toBe("http://127.0.0.1:7474");
    expect(liveOrigin(" http://localhost:7474/db/neo4j ").origin).toBe("http://localhost:7474");
  });

  it("is refused on any other host, scheme, or with credentials", () => {
    for (const text of ["http://192.168.1.20:7474", "http://example.com:7474", "http://127.0.0.2:7474", "http://[::1]:7474", "https://127.0.0.1:7474", "http://u:p@127.0.0.1:7474", "127.0.0.1:7474", ""]) {
      expect(() => liveOrigin(text), text).toThrow(AddressError);
    }
  });

  it("is asked only by a page served from this machine", () => {
    expect(servedHere({ hostname: "127.0.0.1" })).toBe(true);
    expect(servedHere({ hostname: "localhost" })).toBe(true);
    expect(servedHere({ hostname: "barid.example.org" })).toBe(false);
  });
});

describe("a poll over the HTTP Query API", () => {
  it("sends the catalogue's statement and parameters, and reads the rows by column", async () => {
    const fetcher = answer({ data: { fields: ["id", "readings"], values: [["LIVE-QA-DOH", 4064]] } });
    const run = await runOver(new URL("http://127.0.0.1:7474"), STATE, { site: "QA-DOH" }, fetcher);
    expect(run.rows).toEqual([{ id: "LIVE-QA-DOH", readings: 4064 }]);
    expect(run.columns).toEqual(["id", "readings"]);
    expect(run.digest).toMatch(/^sha256:[0-9a-f]{64}$/);
    const [url, init] = vi.mocked(fetcher).mock.calls[0] ?? [];
    expect(url).toEqual(new URL(`http://127.0.0.1:7474${QUERY_PATH}`));
    expect(JSON.parse(init?.body as string)).toEqual({ statement: STATE.statement, parameters: { site: "QA-DOH" } });
    expect(init?.credentials).toBe("omit");
  });

  it("refuses another host before a request is made", async () => {
    const fetcher = answer({});
    await expect(runOver(new URL("http://example.com:7474"), STATE, { site: "QA-DOH" }, fetcher)).rejects.toThrow(AddressError);
    await expect(runOver(new URL("http://10.0.0.5:7474"), STATE, { site: "QA-DOH" }, fetcher)).rejects.toThrow(AddressError);
    expect(fetcher).not.toHaveBeenCalled();
  });

  it("refuses wrong parameters before a request is made", async () => {
    const fetcher = answer({});
    await expect(runOver(new URL("http://127.0.0.1:7474"), STATE, { site: 7 }, fetcher)).rejects.toThrow(CatalogueError);
    expect(fetcher).not.toHaveBeenCalled();
  });

  it("fails with the store's own words when it refuses the statement", async () => {
    const fetcher = answer({ errors: [{ code: "Neo.ClientError.Statement.AccessMode", message: "Writes are refused" }] }, 400);
    await expect(runOver(new URL("http://127.0.0.1:7474"), STATE, { site: "QA-DOH" }, fetcher)).rejects.toThrow("Writes are refused");
  });
});
