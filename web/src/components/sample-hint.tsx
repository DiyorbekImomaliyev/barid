import { FlaskConical } from "lucide-react";

import { useDataset } from "@/data/hooks";

import { Button } from "./ui/button";

/** When this store lacks something the sample shows, offer the sample; never swap silently. */
export function SampleHint({ what }: { what: string }) {
  const { datasets, selected, select } = useDataset();
  const sample = datasets.find((d) => d.sample && d.id !== selected);
  if (!sample) return null;
  return (
    <Button size="sm" onClick={() => select(sample.id)}>
      <FlaskConical />
      See {what} in the {sample.title}
    </Button>
  );
}
