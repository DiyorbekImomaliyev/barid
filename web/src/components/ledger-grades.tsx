import { gradesLine, type Grades } from "@/data/fields/audit";

export function LedgerGrades({ grades }: { grades: Grades }) {
  return <p className="max-w-(--measure) type-copy-13 text-text-2">{gradesLine(grades)}</p>;
}
