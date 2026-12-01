import { CircleAlert } from "lucide-react";
import { Link } from "react-router";

import { unreachableText } from "@/data/source";
import { useDataHealth } from "@/data/use-data";
import { time } from "@/lib/format";

/** Under the toolbar while the data on screen is late or offline: keep the shell and the last data, say which. */
export function StaleBanner({ asOf }: { asOf: Date }) {
  const health = useDataHealth();
  if (health === "fresh") return null;
  return (
    <div role="alert" className="flex shrink-0 items-center gap-2 border-b border-border bg-raised px-4 py-2 type-copy-13 text-text">
      <CircleAlert aria-hidden className="size-(--icon) text-text-2" />
      {health === "offline"
        ? `You are offline. Showing what Barid had at ${time(asOf)}.`
        : `${unreachableText()} Showing what it had at ${time(asOf)}.`}
      <Link to="?" className="ml-auto rounded-(--radius-md) px-2 py-1 type-label-13 text-accent hover:bg-hover">
        Try again
      </Link>
    </div>
  );
}
