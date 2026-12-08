import { CircleCheck, X } from "lucide-react";
import { useEffect, useSyncExternalStore } from "react";

import { dismiss, items, subscribe, type ToastItem } from "@/components/ui/toast-store";

import { duration } from "@/lib/tokens";

function ToastRow({ item }: { item: ToastItem }) {
  useEffect(() => {
    const h = window.setTimeout(
      () => {
        dismiss(item.id);
      },
      duration(item.undo ? "dur-toast-undo" : "dur-toast"),
    );
    return () => {
      window.clearTimeout(h);
    };
  }, [item]);
  return (
    <div className="flex w-(--toast-w) max-w-full items-center gap-3 rounded-(--radius-md) border border-border bg-raised py-2.5 pr-2 pl-3 shadow-e2">
      <CircleCheck aria-hidden className="size-(--icon) shrink-0 text-text-2" />
      <span className="min-w-0 flex-1 type-copy-13 text-text">{item.text}</span>
      {item.undo ? (
        <button
          type="button"
          onClick={() => {
            item.undo?.();
            dismiss(item.id);
          }}
          className="h-(--control-sm) rounded-(--radius-md) px-2 type-label-13 text-accent hover:bg-hover"
        >
          Undo
        </button>
      ) : null}
      <button
        type="button"
        aria-label="Close message"
        onClick={() => {
          dismiss(item.id);
        }}
        className="inline-flex size-(--control-sm) items-center justify-center rounded-(--radius-md) text-text-3 hover:bg-hover hover:text-text"
      >
        <X aria-hidden className="size-(--icon-sm)" />
      </button>
    </div>
  );
}

export function Toaster() {
  const list = useSyncExternalStore(subscribe, items);
  return (
    <div
      role="status"
      aria-live="polite"
      className="pointer-events-none fixed bottom-[calc(var(--scrubber-h)+var(--space-unit)*4)] left-[calc(var(--rail-w)+var(--space-unit)*4)] z-(--z-toast) flex flex-col gap-2 max-tablet:inset-x-3 max-tablet:bottom-[calc(env(safe-area-inset-bottom)+var(--space-unit)*3)] max-tablet:items-center [&>*]:pointer-events-auto"
    >
      {list.map((t) => (
        <ToastRow key={t.id} item={t} />
      ))}
    </div>
  );
}
