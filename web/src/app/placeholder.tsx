import { Layers } from "lucide-react";
import { useLocation, useNavigate } from "react-router";

import { Button } from "@/components/ui/button";
import { EmptyState } from "@/components/ui/states";

/** A destination that is not built says in one line what it will hold, with a way back. */
const PREVIEW: Record<string, { title: string; body: string; to: string; go: string }> = {};

/** An empty state is one bold line, one plain line and one action. */
export function Placeholder() {
  const navigate = useNavigate();
  const p = PREVIEW[useLocation().pathname] ?? {
    title: "Not here yet",
    body: "This screen follows in a later round.",
    to: "/today",
    go: "Open Today",
  };
  return (
    <EmptyState
      className="flex-1"
      level={1}
      alert={false}
      icon={Layers}
      title={p.title}
      body={p.body}
      action={
        <Button
          variant="secondary"
          onClick={() => {
            void navigate(p.to);
          }}
        >
          {p.go}
        </Button>
      }
    />
  );
}
