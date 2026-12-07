import { Download } from "lucide-react";
import { useState } from "react";

import { Disclosure } from "@/components/ui/popover";
import { bundleFile } from "@/data/fields/bundle";
import { usePromise } from "@/data/fields/ask-graph";
import type { AuditPack as Pack } from "@/relate/types";

/** The pack's entry in the site's manifest, or null when the bundle carries none. */
async function packOf(site: string): Promise<Pack | null> {
  const manifest = (await bundleFile("manifest.json", site)) as { audit_pack?: Pack } | null;
  return manifest?.audit_pack ?? null;
}

/** A tar's member whose name ends with `name`, as text (ustar: 512-byte headers, octal sizes, data padded to 512). */
function tarMember(tar: ArrayBuffer, name: string): string | null {
  const bytes = new Uint8Array(tar);
  const ascii = new TextDecoder("ascii");
  for (let at = 0; at + 512 <= bytes.length; ) {
    const header = bytes.subarray(at, at + 512);
    const member = ascii.decode(header.subarray(0, 100)).replace(/\0.*$/s, "");
    if (!member) return null;
    const size = parseInt(ascii.decode(header.subarray(124, 136)).replace(/\0.*$/s, "").trim() || "0", 8);
    if (member.endsWith(name)) return new TextDecoder().decode(bytes.subarray(at + 512, at + 512 + size));
    at += 512 + Math.ceil(size / 512) * 512;
  }
  return null;
}

/** The pack's own README from "Check it with" on: the stock lines that verify it without Barid, and with it. */
async function checkLines(site: string, file: string): Promise<string> {
  const response = await fetch(new URL(`data/${site}/${file}`, document.baseURI));
  if (!response.ok) throw new Error(`Barid could not load ${file} (HTTP ${String(response.status)}).`);
  const readme = tarMember(await response.arrayBuffer(), "/README.txt");
  if (!readme) throw new Error(`${file} holds no README.txt.`);
  const from = readme.indexOf("Check it with");
  return (from < 0 ? readme : readme.slice(from)).trim();
}

const short = (hash: string) => hash.replace(/^sha256:/, "").slice(0, 12);
const size = (bytes: number) => (bytes < 1_000_000 ? `${String(Math.round(bytes / 1000))} kB` : `${(bytes / 1_000_000).toFixed(1)} MB`);

function CheckLines({ site, file }: { site: string; file: string }) {
  const read = usePromise(`${site}|${file}`, () => checkLines(site, file));
  if (read.phase === "error") return <p className="type-copy-12 text-text-2">{read.error.message}</p>;
  if (read.phase === "loading") return <p className="type-copy-12 text-text-3">Reading the pack&rsquo;s README…</p>;
  return (
    <pre data-pack-readme="" className="mt-2 overflow-x-auto rounded-(--radius-md) bg-bg p-3 type-mono-12 whitespace-pre text-text-2">
      {read.value}
    </pre>
  );
}

/**
 * The proof to take away: the site's audit pack (the decision record as one tar, from `make web-data`), its size and the
 * short fingerprint of the store it was made from; behind a click, the lines in the pack's own README that check it.
 */
export function AuditPackLink({ site }: { site: string }) {
  const read = usePromise(`pack|${site}`, () => packOf(site));
  const [opened, setOpened] = useState(false);
  if (read.phase !== "ready" || !read.value) return null;
  const pack = read.value;
  return (
    <div className="flex flex-col gap-1" data-audit-pack={pack.file}>
      <p className="flex flex-wrap items-center gap-x-3 gap-y-1">
        <a
          href={`data/${site}/${pack.file}`}
          download={pack.file}
          className="inline-flex items-center gap-1.5 type-label-13 text-accent hover:underline"
        >
          <Download aria-hidden className="size-(--icon-sm)" />
          Download the audit pack ({size(pack.bytes)})
        </a>
        <span className="type-mono-12 text-text-3" title={`Store fingerprint ${pack.store_fingerprint}`} data-store-fingerprint={pack.store_fingerprint}>
          store {short(pack.store_fingerprint)}
        </span>
      </p>
      <Disclosure
        summary="How to check it"
        buttonClassName="type-copy-12"
        onOpenChange={(o) => {
          if (o) setOpened(true);
        }}
      >
        {opened ? <CheckLines site={site} file={pack.file} /> : null}
      </Disclosure>
    </div>
  );
}
