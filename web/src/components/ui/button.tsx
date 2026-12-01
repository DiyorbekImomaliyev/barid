import type { ButtonHTMLAttributes, ReactNode } from "react";

import { cn } from "@/lib/cn";

type Variant = "primary" | "secondary" | "ghost" | "danger";

const VARIANT: Record<Variant, string> = {
  primary: "bg-accent-solid text-on-solid hover:bg-accent-solid-hover",
  secondary: "bg-surface text-text border border-border-strong hover:bg-hover",
  ghost: "text-text-2 hover:bg-hover hover:text-text",
  danger: "bg-danger-solid text-on-solid hover:bg-danger-solid-hover",
};

export interface ButtonProps extends ButtonHTMLAttributes<HTMLButtonElement> {
  variant?: Variant;
  size?: "sm" | "md";
  icon?: ReactNode;
}

/** 32 px (28 px in toolbars), radius 8, label-14, verb + object labels. */
export function Button({ variant = "secondary", size = "md", icon, className, children, type = "button", ...rest }: ButtonProps) {
  return (
    <button
      type={type}
      className={cn(
        "inline-flex shrink-0 items-center justify-center gap-2 rounded-(--radius-md) px-3 type-label-14 whitespace-nowrap",
        "transition-colors duration-(--dur-1) ease-(--ease-standard) disabled:pointer-events-none disabled:text-text-disabled",
        size === "md" ? "h-(--control)" : "h-(--control-sm) px-2.5 type-label-13",
        VARIANT[variant],
        className,
      )}
      {...rest}
    >
      {icon}
      {children}
    </button>
  );
}
