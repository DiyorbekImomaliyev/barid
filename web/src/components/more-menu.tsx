import { EyeOff, MoreHorizontal } from "lucide-react";
import { DropdownMenu } from "radix-ui";

import { tokenNumber } from "@/lib/tokens";

/** One main action per card; Dismiss sits in the standard "more" menu beside it. */
export function MoreMenu({ title, onDismiss }: { title: string; onDismiss: () => void }) {
  return (
    <DropdownMenu.Root modal={false}>
      <DropdownMenu.Trigger
        aria-label={`More actions: ${title}`}
        className="inline-flex size-(--control) items-center justify-center rounded-(--radius-md) text-text-2 hover:bg-hover hover:text-text data-[state=open]:bg-overlay"
      >
        <MoreHorizontal aria-hidden className="size-(--icon)" />
      </DropdownMenu.Trigger>
      <DropdownMenu.Content
        align="end"
        sideOffset={tokenNumber("space-unit")}
        className="z-(--z-popover) min-w-40 rounded-(--radius-md) border border-border bg-raised p-1 shadow-e2"
      >
        <DropdownMenu.Item
          onSelect={onDismiss}
          className="flex h-(--control) cursor-default items-center gap-2 rounded-(--radius-sm) px-2 type-copy-13 text-text outline-none select-none data-[highlighted]:bg-hover"
        >
          <EyeOff aria-hidden className="size-(--icon-sm) text-text-2" />
          Dismiss…
        </DropdownMenu.Item>
      </DropdownMenu.Content>
    </DropdownMenu.Root>
  );
}
