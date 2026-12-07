import { ChevronDown, ChevronRight, Info } from "lucide-react";
import { DropdownMenu, Popover } from "radix-ui";
import { useId, useState, type ReactElement, type ReactNode } from "react";

import { cn } from "@/lib/cn";
import { tokenNumber } from "@/lib/tokens";

/**
 * The one popover. Click or Enter opens it, focus moves in, Esc returns it.
 * `keep` keeps the content in the DOM while closed (hidden), so tagged figures inside can still be checked.
 */
export function Pop({
  trigger,
  children,
  label,
  side = "bottom",
  align = "start",
  keep = false,
  wide = false,
  defaultOpen = false,
}: {
  trigger: ReactElement;
  children: ReactNode;
  label: string;
  side?: "top" | "bottom" | "left" | "right" | undefined;
  align?: "start" | "center" | "end";
  keep?: boolean | undefined;
  wide?: boolean;
  defaultOpen?: boolean;
}) {
  return (
    <Popover.Root defaultOpen={defaultOpen}>
      <Popover.Trigger asChild>{trigger}</Popover.Trigger>
      <Popover.Portal forceMount={keep ? true : undefined}>
        <Popover.Content
          forceMount={keep ? true : undefined}
          aria-label={label}
          side={side}
          align={align}
          sideOffset={tokenNumber("space-unit") * 2}
          collisionPadding={16}
          className={cn(
            "z-(--z-popover) flex flex-col gap-2 rounded-(--radius-md) border border-border bg-raised p-3 type-copy-13 text-text-2 shadow-e2 data-[state=closed]:hidden",
            wide ? "w-(--popover-w)" : "w-(--pop-w)",
          )}
        >
          {children}
        </Popover.Content>
      </Popover.Portal>
    </Popover.Root>
  );
}

/** An info mark: the sentence that used to sit on the page, one click away. */
export function InfoMark({
  label,
  children,
  keep,
  className,
  side,
}: {
  label: string;
  children: ReactNode;
  keep?: boolean;
  className?: string;
  side?: "top" | "bottom" | "left" | "right";
}) {
  return (
    <Pop
      label={label}
      keep={keep}
      side={side}
      trigger={
        <button
          type="button"
          aria-label={label}
          className={cn(
            "inline-flex size-5 shrink-0 items-center justify-center rounded-(--radius-full) text-text-3 hover:bg-hover hover:text-text data-[state=open]:bg-accent-subtle data-[state=open]:text-accent",
            className,
          )}
        >
          <Info aria-hidden className="size-(--icon-sm)" />
        </button>
      }
    >
      {children}
    </Pop>
  );
}

/** An expandable row: a button with aria-expanded; the content stays in the DOM while hidden. */
export function Disclosure({
  summary,
  children,
  defaultOpen = false,
  className,
  buttonClassName,
  right,
  onOpenChange,
}: {
  summary: ReactNode;
  children: ReactNode;
  defaultOpen?: boolean;
  className?: string;
  buttonClassName?: string;
  right?: ReactNode;
  /** Told when it opens or closes, so content can wait for its first opening. */
  onOpenChange?: (open: boolean) => void;
}) {
  const [open, setOpen] = useState(defaultOpen);
  const id = useId();
  return (
    <div className={className}>
      <div className="flex items-center gap-2">
        <button
          type="button"
          aria-expanded={open}
          aria-controls={id}
          onClick={() => {
            setOpen(!open);
            onOpenChange?.(!open);
          }}
          className={cn(
            "-mx-1 inline-flex min-h-7 items-center gap-1.5 rounded-(--radius-sm) px-1 text-left type-label-13 text-text-2 hover:bg-hover hover:text-text",
            buttonClassName,
          )}
        >
          {open ? <ChevronDown aria-hidden className="size-(--icon-sm) shrink-0" /> : <ChevronRight aria-hidden className="size-(--icon-sm) shrink-0" />}
          {summary}
        </button>
        {right}
      </div>
      <div id={id} hidden={!open}>
        {children}
      </div>
    </div>
  );
}

/** A compact single-choice menu (speeds, ranges, sites): the trigger shows the current choice. */
export function MenuSelect<T extends string>({
  label,
  value,
  items,
  onChange,
  trigger,
  className,
}: {
  label: string;
  value: T;
  items: { value: T; label: string; hint?: string }[];
  onChange: (v: T) => void;
  trigger?: ReactNode;
  className?: string;
}) {
  const current = items.find((i) => i.value === value);
  return (
    <DropdownMenu.Root modal={false}>
      <DropdownMenu.Trigger
        aria-label={`${label}: ${current?.label ?? value}`}
        className={cn(
          "inline-flex h-(--control-sm) shrink-0 items-center gap-1 rounded-(--radius-md) px-2 type-label-13 whitespace-nowrap text-text-2 hover:bg-hover hover:text-text data-[state=open]:bg-overlay data-[state=open]:text-text",
          className,
        )}
      >
        {trigger ?? current?.label}
        <ChevronDown aria-hidden className="size-(--icon-sm) text-text-3" />
      </DropdownMenu.Trigger>
      <DropdownMenu.Content
        sideOffset={tokenNumber("space-unit")}
        collisionPadding={16}
        className="z-(--z-popover) min-w-32 rounded-(--radius-md) border border-border bg-raised p-1 shadow-e2"
      >
        <DropdownMenu.Label className="px-2 py-1 type-copy-12 text-text-2">{label}</DropdownMenu.Label>
        <DropdownMenu.RadioGroup
          value={value}
          onValueChange={(v) => {
            onChange(v as T);
          }}
        >
          {items.map((i) => (
            <DropdownMenu.RadioItem
              key={i.value}
              value={i.value}
              className="relative flex h-(--control-sm) cursor-default items-center gap-2 rounded-(--radius-sm) pr-2 pl-6 type-copy-13 text-text outline-none select-none data-[highlighted]:bg-hover"
            >
              <DropdownMenu.ItemIndicator className="absolute left-2 size-1.5 rounded-(--radius-full) bg-accent" />
              {i.label}
              {i.hint ? <span className="ml-auto pl-3 type-copy-12 text-text-2">{i.hint}</span> : null}
            </DropdownMenu.RadioItem>
          ))}
        </DropdownMenu.RadioGroup>
      </DropdownMenu.Content>
    </DropdownMenu.Root>
  );
}
