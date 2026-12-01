export interface ToastItem {
  id: number;
  text: string;
  undo?: () => void;
}

let list: ToastItem[] = [];
let next = 1;
const listeners = new Set<() => void>();
const emit = () => {
  for (const l of listeners) l();
};

/** Bottom-left above the scrubber, 6 s (10 s with Undo), role="status". */
export function toast(text: string, undo?: () => void) {
  list = [...list.slice(-2), { id: next++, text, ...(undo ? { undo } : {}) }];
  emit();
}

export function dismiss(id: number) {
  list = list.filter((t) => t.id !== id);
  emit();
}

export const items = () => list;

export function subscribe(l: () => void) {
  listeners.add(l);
  return () => {
    listeners.delete(l);
  };
}
