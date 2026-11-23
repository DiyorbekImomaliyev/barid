import { Slot } from "radix-ui";
import type { ComponentProps } from "react";

import { cn } from "@/lib/cn";

const VARIANTS = {
  primary: "bg-accent text-accent-fg shadow-sm hover:bg-accent/90 active:bg-accent/85",
  secondary: "border border-border bg-surface text-fg shadow-sm hover:border-border-strong hover:bg-surface-2",
  ghost: "text-fg-2 hover:bg-surface-2 hover:text-fg",
  subtle: "bg-surface-2 text-fg hover:bg-surface-3",
} as const;

const SIZES = {
  sm: "h-7 gap-1.5 rounded-sm px-2.5 text-xs",
  md: "h-8 gap-2 rounded-md px-3 text-sm",
  lg: "h-10 gap-2 rounded-md px-4 text-base",
  icon: "size-8 rounded-md",
  "icon-sm": "size-7 rounded-sm",
} as const;

export interface ButtonProps extends ComponentProps<"button"> {
  variant?: keyof typeof VARIANTS;
  size?: keyof typeof SIZES;
  /** Render the child element (a link, say) with the button's styling. */
  asChild?: boolean;
}

export function Button({ variant = "secondary", size = "md", asChild = false, className, type, ...props }: ButtonProps) {
  const classes = cn(
    "inline-flex shrink-0 cursor-pointer items-center justify-center font-medium whitespace-nowrap transition-colors select-none",
    "disabled:pointer-events-none disabled:opacity-50 [&_svg]:size-4 [&_svg]:shrink-0",
    VARIANTS[variant],
    SIZES[size],
    className,
  );
  if (asChild) return <Slot.Root className={classes} {...props} />;
  return <button type={type ?? "button"} className={classes} {...props} />;
}
