import { FlaskConical } from "lucide-react";
import type { ReactNode } from "react";

import { useDataset } from "@/data/hooks";

import { Badge } from "./ui/badge";
import { Tooltip } from "./ui/tooltip";

interface ViewHeaderProps {
  title: ReactNode;
  description?: ReactNode;
  actions?: ReactNode;
}

/** Page title with the honesty label: simulated data always says so. */
export function ViewHeader({ title, description, actions }: ViewHeaderProps) {
  const { manifest } = useDataset();
  return (
    <header className="mb-6 flex flex-wrap items-end justify-between gap-x-6 gap-y-3">
      <div className="min-w-0">
        <div className="flex flex-wrap items-center gap-2">
          <h1 className="text-xl font-semibold tracking-tight-display text-fg md:text-2xl">{title}</h1>
          {manifest?.simulated ? (
            <Tooltip label={`${manifest.provenance.source} · ${manifest.provenance.licence}. Not measured data.`}>
              <Badge tone="info" tabIndex={0} className="cursor-help">
                <FlaskConical aria-hidden />
                Simulated
              </Badge>
            </Tooltip>
          ) : null}
        </div>
        {description ? <p className="mt-1 max-w-3xl text-sm text-fg-2">{description}</p> : null}
      </div>
      {actions ? <div className="flex flex-wrap items-center gap-2">{actions}</div> : null}
    </header>
  );
}
