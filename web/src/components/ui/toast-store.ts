/** A second thing a message offers beside Undo, such as saving the file it is about. */
export interface ToastAction {
  label: string;
  run: () => void;
}

export interface ToastItem {
  id: number;
  text: string;
  undo?: () => void;
  action?: ToastAction;
}

let list: ToastItem[] = [];
let next = 1;
const listeners = new Set<() => void>();
const emit = () => {
  for (const l of listeners) l();
};

/** Bottom-left above the scrubber, 6 s (10 s with Undo or an action), role="status". */
export function toast(text: string, undo?: () => void, action?: ToastAction) {
  list = [...list.slice(-2), { id: next++, text, ...(undo ? { undo } : {}), ...(action ? { action } : {}) }];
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
