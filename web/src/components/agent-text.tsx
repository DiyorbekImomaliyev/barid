import { ChevronDown, ChevronRight } from "lucide-react";
import { useState } from "react";

import { Fact } from "@/components/fact";
import { Tooltip } from "@/components/ui/tooltip";
import type { CampusState } from "@/data/campus";
import type { Names } from "@/data/names";
import { plainParts } from "@/data/plain";
import { cn } from "@/lib/cn";

function entityName(id: string, names: Names): string {
  if (id === "DCP-1") return names.plant;
  if (id.startsWith("ETS-")) return names.ets(id);
  if (/-AHU-\d$/.test(id)) return `${names.building(id.split("-")[0] ?? "")} ${names.ahu(id).toLowerCase()}`;
  return names.zone(id.replace(/-VAV$/, ""));
}

/**
 * The agent's text in plain words, with ids as named chips (a room-group chip selects it)
 * and Barid's own facts in place of the agent's rounding; the stored text one click away, unchanged.
 */
export function AgentText({
  cs,
  text,
  onZone,
  showRaw = true,
  small = false,
  strong = false,
  className,
}: {
  cs: CampusState;
  text: string;
  onZone?: ((id: string) => void) | undefined;
  /** Off for Barid's own one-line posts, which are already plain. */
  showRaw?: boolean;
  small?: boolean;
  /** The one bold answer line the agent panel opens on. */
  strong?: boolean;
  className?: string;
}) {
  const [raw, setRaw] = useState(false);
  const parts = plainParts(text, cs.facts);
  return (
    // `data-agent-text`: the agent's recorded words, quoted as written; the facts check holds product copy, not quotes, to its word list.
    <div data-agent-text="" className={cn("flex flex-col gap-2", className)}>
      <p className={cn("text-text", strong ? "type-label-14" : small ? "type-copy-13" : "type-copy-14")}>
        {parts.map((p, i) => {
          if ("fact" in p) return <Fact key={i} f={p.fact} />;
          if ("text" in p) return <span key={i}>{p.text}</span>;
          const zone = /-L\d-Z\d$/.test(p.entity);
          const chip = (
            <button
              type="button"
              onClick={zone && onZone ? () => onZone(p.entity) : undefined}
              className="mx-0.5 inline-flex h-5 items-center rounded-(--radius-sm) border border-border bg-raised px-1.5 align-baseline type-label-12 text-text hover:border-border-strong"
            >
              {entityName(p.entity, cs.names)}
            </button>
          );
          return zone && onZone ? (
            <Tooltip key={i} label={`${p.entity} · select in the model`}>
              {chip}
            </Tooltip>
          ) : (
            <Tooltip key={i} label={p.entity}>
              {chip}
            </Tooltip>
          );
        })}
      </p>
      {showRaw ? (
        <button
          type="button"
          aria-expanded={raw}
          onClick={() => {
            setRaw((v) => !v);
          }}
          className="-mx-1 inline-flex h-6 items-center gap-1 self-start rounded-(--radius-sm) px-1 type-copy-12 text-text-2 hover:bg-hover hover:text-text"
        >
          {raw ? <ChevronDown aria-hidden className="size-(--icon-sm)" /> : <ChevronRight aria-hidden className="size-(--icon-sm)" />}
          The agent&rsquo;s note, as written
        </button>
      ) : null}
      {showRaw && raw ? <p className="rounded-(--radius-md) bg-bg px-3 py-2 type-copy-12 text-text-2">{text}</p> : null}
    </div>
  );
}
