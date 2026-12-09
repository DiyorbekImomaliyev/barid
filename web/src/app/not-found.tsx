import { MapPinOff } from "lucide-react";
import { useLayoutEffect } from "react";
import { useNavigate } from "react-router";

import { Button } from "@/components/ui/button";
import { EmptyState } from "@/components/ui/states";
import { useSite } from "@/data/prefs";
import { setReady } from "@/data/use-data";

/** An address no screen answers: one bold line, one plain line and one action back to the site's first screen. */
export function NotFound() {
  const navigate = useNavigate();
  const home = useSite() === "hotel" ? { to: "/tonight", label: "Open Tonight" } : { to: "/today", label: "Open Today" };
  // Nothing to load: the screen is drawn as soon as it renders.
  useLayoutEffect(() => {
    setReady(true);
  }, []);
  return (
    <EmptyState
      className="flex-1"
      level={1}
      alert={false}
      icon={MapPinOff}
      title="No screen at this address"
      body="The link may be old or mistyped."
      action={
        <Button
          variant="secondary"
          onClick={() => {
            void navigate(home.to);
          }}
        >
          {home.label}
        </Button>
      }
    />
  );
}
