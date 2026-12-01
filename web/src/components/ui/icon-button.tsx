import type { ButtonHTMLAttributes, ReactNode } from "react";

import { Tooltip } from "@/components/ui/tooltip";
import { cn } from "@/lib/cn";

interface Props extends ButtonHTMLAttributes<HTMLButtonElement> {
  label: string;
  shortcut?: string;
  size?: "sm" | "md";
  pressed?: boolean;
  children: ReactNode;
  tooltipSide?: "top" | "bottom" | "left" | "right";
}

/** 32 x 32 (28 in toolbars), icon 16, tooltip with name and shortcut. */
export function IconButton({ label, shortcut, size = "md", pressed, children, className, tooltipSide, ...rest }: Props) {
  return (
    <Tooltip
      side={tooltipSide ?? "top"}
      label={
        <span className="inline-flex items-center gap-2">
          {label}
          {shortcut ? <kbd className="type-mono-12 text-text-3">{shortcut}</kbd> : null}
        </span>
      }
    >
      <button
        type="button"
        aria-label={label}
        aria-pressed={pressed}
        className={cn(
          "inline-flex shrink-0 items-center justify-center rounded-(--radius-md) text-text-2 transition-colors duration-(--dur-1)",
          "hover:bg-hover hover:text-text aria-pressed:bg-overlay aria-pressed:text-text",
          size === "md" ? "size-(--control)" : "size-(--control-sm)",
          className,
        )}
        {...rest}
      >
        {children}
      </button>
    </Tooltip>
  );
}
