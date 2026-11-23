import { isRouteErrorResponse, Link, useRouteError } from "react-router";

import { Button } from "@/components/ui/button";
import { EmptyState, ErrorState } from "@/components/ui/states";

export function RouteError() {
  const error = useRouteError();
  const message = isRouteErrorResponse(error)
    ? `${String(error.status)} ${error.statusText}`
    : error instanceof Error
      ? error
      : String(error);
  return (
    <div className="mx-auto max-w-xl px-4 py-16">
      <ErrorState title="Something went wrong in this view" error={message}>
        <Button asChild size="sm" className="mt-3">
          <Link to="/">Back to the overview</Link>
        </Button>
      </ErrorState>
    </div>
  );
}

export function NotFound() {
  return (
    <EmptyState title="There is no view here" action={<Button asChild size="sm"><Link to="/">Go to the overview</Link></Button>}>
      The link may be from an older version of the explorer.
    </EmptyState>
  );
}
