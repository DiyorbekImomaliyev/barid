import { Component, type ReactNode } from "react";

import { retryData } from "@/data/use-data";

interface State {
  error: Error | null;
}

/** Shows `fallback` in place of a failed subtree. Its retry starts a fresh data load and draws the subtree again. */
export class ErrorBoundary extends Component<{ fallback: (e: Error, retry: () => void) => ReactNode; children: ReactNode }, State> {
  override state: State = { error: null };

  static getDerivedStateFromError(error: Error): State {
    return { error };
  }

  override render() {
    if (this.state.error)
      return this.props.fallback(this.state.error, () => {
        retryData();
        this.setState({ error: null });
      });
    return this.props.children;
  }
}
