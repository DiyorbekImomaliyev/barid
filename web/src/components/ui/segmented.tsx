import { ToggleGroup } from "radix-ui";
import type { ReactNode } from "react";

import { Tooltip } from "@/components/ui/tooltip";
import { cn } from "@/lib/cn";

export interface SegmentedItem<T extends string> {
  value: T;
  label: ReactNode;
  ariaLabel?: string;
  /** A disabled control says why in its tooltip. */
  disabled?: boolean;
  hint?: string;
}

/** 28 px, overlay track, selected segment raised + text, others text-2. */
export function Segmented<T extends string>({
  items,
  value,
  onChange,
  label,
  className,
}: {
  items: SegmentedItem<T>[];
  value: T;
  onChange: (v: T) => void;
  label: string;
  className?: string;
}) {
  return (
    <ToggleGroup.Root
      type="single"
      aria-label={label}
      value={value}
      onValueChange={(v) => {
        if (v) onChange(v as T);
      }}
      className={cn("inline-flex h-(--control-sm) items-center gap-0.5 rounded-(--radius-md) bg-overlay p-0.5", className)}
    >
      {items.map((it) => {
        const item = (
          <ToggleGroup.Item
            key={it.value}
            value={it.value}
            aria-label={it.ariaLabel}
            disabled={it.disabled}
            className={cn(
              "inline-flex h-full items-center gap-1.5 rounded-(--radius-sm) px-2.5 type-label-13 text-text-2 transition-colors duration-(--dur-1)",
              "hover:text-text disabled:text-text-disabled disabled:hover:text-text-disabled data-[state=on]:bg-raised data-[state=on]:text-text data-[state=on]:shadow-e2",
            )}
          >
            {it.label}
          </ToggleGroup.Item>
        );
        return it.hint ? (
          <Tooltip key={it.value} label={it.hint}>
            <span className="inline-flex h-full">{item}</span>
          </Tooltip>
        ) : (
          item
        );
      })}
    </ToggleGroup.Root>
  );
}
