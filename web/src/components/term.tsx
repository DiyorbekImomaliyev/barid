import type { ReactNode } from "react";

import { Pop } from "@/components/ui/popover";
import { GLOSSARY, type GlossaryTerm } from "@/data/glossary";
import { cn } from "@/lib/cn";

export function Term({ k, children, className }: { k: GlossaryTerm; children: ReactNode; className?: string }) {
  return (
    <Pop
      label={`What "${k}" means`}
      trigger={
        <button
          type="button"
          className={cn(
            "rounded-(--radius-sm) text-left underline decoration-text-3 decoration-dotted underline-offset-2 hover:text-text data-[state=open]:text-text",
            className,
          )}
        >
          {children}
        </button>
      }
    >
      <p className="type-copy-13 text-text">{GLOSSARY[k]}</p>
    </Pop>
  );
}
