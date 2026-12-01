import type { DatasetField } from "@/data/source";

/**
 * The Dataset fields read by what is on screen now. Each mounted reader holds its fields until it unmounts, so the
 * set follows the screen without any view listing its fields; the "Sample" pill reads it against the registry.
 */
export class FieldsInUse {
  private readonly counts = new Map<DatasetField, number>();
  private readonly listeners = new Set<() => void>();
  private current: readonly DatasetField[] = [];

  /** Hold `fields` until the returned release is called. */
  hold(fields: readonly DatasetField[]): () => void {
    for (const f of fields) this.counts.set(f, (this.counts.get(f) ?? 0) + 1);
    this.changed();
    let held = true;
    return () => {
      if (!held) return;
      held = false;
      for (const f of fields) {
        const n = (this.counts.get(f) ?? 0) - 1;
        if (n > 0) this.counts.set(f, n);
        else this.counts.delete(f);
      }
      this.changed();
    };
  }

  /** The fields held now; the same array until the set changes. */
  readonly snapshot = (): readonly DatasetField[] => this.current;

  readonly subscribe = (listener: () => void): (() => void) => {
    this.listeners.add(listener);
    return () => {
      this.listeners.delete(listener);
    };
  };

  private changed() {
    const next = [...this.counts.keys()].sort();
    if (next.length === this.current.length && next.every((f, i) => f === this.current[i])) return;
    this.current = next;
    for (const l of this.listeners) l();
  }
}
