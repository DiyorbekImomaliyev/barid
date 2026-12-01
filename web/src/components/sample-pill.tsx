import { FlaskConical } from "lucide-react";

import { Pop } from "@/components/ui/popover";
import { FIELDS } from "@/data/fields/registry";
import { useSampleFields } from "@/data/use-data";

/** "a, b and c" */
function list(words: string[]): string {
  return words.length < 2 ? (words[0] ?? "") : `${words.slice(0, -1).join(", ")} and ${words.at(-1) ?? ""}`;
}

/**
 * "Sample" in the top bar while anything on screen reads a field a fixture serves; the popover names those fields.
 * One pill for the whole screen, driven by the field registry, so it leaves a screen by itself once every field the
 * screen reads comes from Barid's data.
 */
export function SamplePill() {
  const fields = useSampleFields();
  if (fields.length === 0) return null;
  return (
    <Pop
      label="About this sample"
      align="end"
      trigger={
        <button
          type="button"
          data-testid="sample-pill"
          data-fields={fields.join(" ")}
          className="inline-flex h-5 items-center gap-1 rounded-(--radius-full) bg-overlay px-2 type-label-12 whitespace-nowrap text-text-2 hover:text-text data-[state=open]:text-text"
        >
          <FlaskConical aria-hidden className="size-(--icon-sm)" />
          Sample
        </button>
      }
    >
      <p className="type-copy-13 text-text">
        This screen shows sample data: {list(fields.map((f) => FIELDS[f].label))}. These are fixed examples, not yet read from
        Barid&apos;s data.
      </p>
    </Pop>
  );
}
