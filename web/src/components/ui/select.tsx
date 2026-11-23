import { Check, ChevronsUpDown } from "lucide-react";
import { Select as RSelect } from "radix-ui";
import type { ReactNode } from "react";

import { cn } from "@/lib/cn";

export interface SelectOption {
  value: string;
  label: ReactNode;
  hint?: ReactNode;
}

interface SelectProps {
  value: string;
  onChange: (value: string) => void;
  options: readonly SelectOption[];
  label: string;
  className?: string;
  size?: "sm" | "md";
  /** Shown while `value` is "". */
  placeholder?: string;
}

export function Select({ value, onChange, options, label, className, size = "md", placeholder }: SelectProps) {
  return (
    <RSelect.Root value={value} onValueChange={onChange}>
      <RSelect.Trigger
        aria-label={label}
        className={cn(
          "inline-flex min-w-0 cursor-pointer items-center justify-between gap-2 rounded-md border border-border bg-surface text-fg shadow-sm",
          "hover:border-border-strong data-[placeholder]:text-fg-3",
          size === "sm" ? "h-7 px-2 text-xs" : "h-8 px-2.5 text-sm",
          className,
        )}
      >
        <span className="truncate">
          <RSelect.Value placeholder={placeholder} />
        </span>
        <RSelect.Icon className="text-fg-3">
          <ChevronsUpDown className="size-3.5" />
        </RSelect.Icon>
      </RSelect.Trigger>
      <RSelect.Portal>
        <RSelect.Content
          position="popper"
          sideOffset={4}
          collisionPadding={8}
          className="z-50 max-h-[min(var(--radix-select-content-available-height),360px)] min-w-[var(--radix-select-trigger-width)] overflow-hidden rounded-md border border-border bg-surface shadow-md"
        >
          <RSelect.Viewport className="p-1">
            {options.map((option) => (
              <RSelect.Item
                key={option.value}
                value={option.value}
                className="relative flex cursor-pointer items-center gap-2 rounded-sm py-1.5 pr-2 pl-7 text-sm text-fg outline-none select-none data-[highlighted]:bg-surface-2"
              >
                <RSelect.ItemIndicator className="absolute left-2 inline-flex text-accent-text">
                  <Check className="size-3.5" />
                </RSelect.ItemIndicator>
                <RSelect.ItemText>{option.label}</RSelect.ItemText>
                {option.hint ? <span className="ml-auto pl-3 text-xs text-fg-3">{option.hint}</span> : null}
              </RSelect.Item>
            ))}
          </RSelect.Viewport>
        </RSelect.Content>
      </RSelect.Portal>
    </RSelect.Root>
  );
}
