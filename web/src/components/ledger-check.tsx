import { CircleAlert, Download, ShieldCheck } from "lucide-react";
import { useState } from "react";

import { Button } from "@/components/ui/button";
import type { Audit } from "@/data/fields/audit";
import { ledgerFile, verdictText, verifyChain, type Verdict } from "@/lib/ledger-verify";

/** Saves a file from the page: no server is involved. */
function save(name: string, text: string) {
  const url = URL.createObjectURL(new Blob([text], { type: "application/x-ndjson" }));
  const link = document.createElement("a");
  link.href = url;
  link.download = name;
  link.click();
  URL.revokeObjectURL(url);
}

/**
 * "Verify" recomputes the whole chain here, from the genesis, with the hash the writer uses; "Download record" saves the
 * ledger with the result. A change to the chain (a decision, a reset) clears the last result.
 */
export function LedgerCheck({ audit }: { audit: Audit }) {
  const head = audit.chain.at(-1)?.hash ?? null;
  const [checked, setChecked] = useState<{ head: string | null; verdict: Verdict } | null>(null);
  const [busy, setBusy] = useState(false);
  const verdict = checked?.head === head ? checked.verdict : null;

  const check = async (): Promise<Verdict> => {
    const result = await verifyChain(audit.chain, audit.published);
    setChecked({ head, verdict: result });
    return result;
  };
  const run = async (then?: (v: Verdict) => void) => {
    setBusy(true);
    try {
      const result = await check();
      then?.(result);
    } finally {
      setBusy(false);
    }
  };
  const download = () => {
    void run((v) => {
      const file = ledgerFile(audit.chain[0]?.subject ?? "site", audit.chain, v, new Date());
      save(file.name, file.text);
    });
  };

  return (
    <div className="flex flex-col gap-2">
      <div className="flex flex-wrap items-center gap-2">
        <Button
          data-tour="verify"
          variant="secondary"
          disabled={busy || audit.cut || audit.chain.length === 0}
          icon={<ShieldCheck aria-hidden className="size-(--icon-sm)" />}
          onClick={() => {
            void run();
          }}
        >
          Verify
        </Button>
        <Button variant="secondary" disabled={busy || audit.cut || audit.chain.length === 0} icon={<Download aria-hidden className="size-(--icon-sm)" />} onClick={download}>
          Download record
        </Button>
      </div>
      {audit.cut ? <p className="type-copy-12 text-text-2">The log is longer than this page reads, so the whole chain cannot be checked here.</p> : null}
      <div role="status" data-verdict={verdict ? (verdict.ok ? "ok" : "broken") : undefined}>
        {verdict ? (
          <p className={`flex items-start gap-1.5 type-copy-13 ${verdict.ok ? "text-ok-fg" : "text-fault-fg"}`}>
            {verdict.ok ? <ShieldCheck aria-hidden className="mt-0.5 size-(--icon-sm) shrink-0" /> : <CircleAlert aria-hidden className="mt-0.5 size-(--icon-sm) shrink-0" />}
            <span>{verdictText(verdict)}</span>
          </p>
        ) : null}
      </div>
    </div>
  );
}
