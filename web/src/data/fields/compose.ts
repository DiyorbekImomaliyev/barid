import { DATASET_FIELDS, FIELDS, type FieldOrigin, type FieldRegistry } from "@/data/fields/registry";
import type { DataSource, Dataset, DatasetField } from "@/data/source";

/** Reads one field. A source implements it for the fields of its origin. */
export type FieldReader = <K extends DatasetField>(field: K) => Promise<Dataset[K]>;

/**
 * One DataSource over several origins: each field is read by the reader its registry entry names, all in parallel.
 * A field whose origin has no reader fails the load, so a half-wired swap is caught on the first screen.
 */
export function composeSource(readers: Partial<Record<FieldOrigin, FieldReader>>, registry: FieldRegistry = FIELDS): DataSource {
  return {
    async load() {
      const values = await Promise.all(
        DATASET_FIELDS.map((field) => {
          const { origin } = registry[field];
          const read = readers[origin];
          if (!read) throw new Error(`No reader serves "${origin}" fields, so "${field}" cannot load.`);
          return read(field);
        }),
      );
      return Object.fromEntries(DATASET_FIELDS.map((field, i) => [field, values[i]])) as unknown as Dataset;
    },
  };
}

/** Loads once and shares the result; a failed load is forgotten so the next call tries again. */
export function once(source: DataSource): DataSource {
  let pending: Promise<Dataset> | null = null;
  return {
    load() {
      pending ??= source.load().catch((error: unknown) => {
        pending = null;
        throw error;
      });
      return pending;
    },
  };
}
