import { cn } from "@/lib/cn";

/** Six-armed mark: a snowflake drawn as cooling paths. Inherits the text colour. */
export function Mark({ className }: { className?: string }) {
  return (
    <svg viewBox="0 0 24 24" aria-hidden className={cn("size-5", className)} fill="none" stroke="currentColor">
      <g strokeWidth="1.8" strokeLinecap="round">
        <path d="M12 2.5v19M3.8 7.25l16.4 9.5M3.8 16.75l16.4-9.5" />
        <path d="M9.6 4.2 12 6.2l2.4-2M9.6 19.8l2.4-2 2.4 2M4.1 10.4l2.9-.9-.6-3M19.9 13.6l-2.9.9.6 3M4.1 13.6l2.9.9-.6 3M19.9 10.4l-2.9-.9.6-3" />
      </g>
    </svg>
  );
}

/** “Barid · بارد”: the name and its Arabic root, “cool”. */
export function Wordmark({ className }: { className?: string }) {
  return (
    <span className={cn("inline-flex items-center gap-2 text-fg", className)}>
      <span className="flex size-7 items-center justify-center rounded-md bg-accent text-accent-fg shadow-sm">
        <Mark className="size-4" />
      </span>
      <span className="text-[15px] font-semibold tracking-tight-display">Barid</span>
      <span aria-hidden className="text-fg-3">
        ·
      </span>
      <span lang="ar" dir="rtl" className="font-arabic text-[15px] text-fg-2">
        بارد
      </span>
    </span>
  );
}
