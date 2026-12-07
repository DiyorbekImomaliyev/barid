import { useEffect, useMemo, type ReactNode } from "react";
import { useSearchParams } from "react-router";

import { bundleReader } from "@/data/fields/bundle";
import { composeSource, once } from "@/data/fields/compose";
import type { DataSource } from "@/data/source";
import { relateReader } from "@/data/source-wasm";
import { forcedStateOf, forceState, healthOf } from "@/data/states";
import { DataContext, retryData, useLoadGeneration, useOnline } from "@/data/use-data";

/**
 * The app's data source: each field from where its registry entry says (a catalogue query in the browser's
 * Relate engine, or a file of the bundle), loaded once and shared by every screen. Each load gets fresh readers, so a
 * retry after a failure fetches again instead of replaying it.
 */
const appSource = once({ load: () => composeSource({ relate: relateReader(), bundle: bundleReader() }).load() });

/**
 * Provides the one dataset load to every screen, shaped by `?state=` when a state is forced. "Try again" and the
 * network coming back after a failed load start a fresh load.
 */
export function DataProvider({ source = appSource, children }: { source?: DataSource; children: ReactNode }) {
  return (
    <Load key={useLoadGeneration()} source={source}>
      {children}
    </Load>
  );
}

/**
 * A load that starts when it is first read (React `use()` calls `then`), not when the page mounts: the hotel's screens,
 * Settings and Help read none of the campus dataset, so they never load the campus graph.
 */
function startWhenRead<T>(start: () => Promise<T>): Promise<T> {
  let running: Promise<T> | null = null;
  const run = () => (running ??= start());
  const lazy: Promise<T> = {
    then: (onFulfilled, onRejected) => run().then(onFulfilled, onRejected),
    catch: (onRejected) => run().catch(onRejected),
    finally: (onFinally) => run().finally(onFinally),
    [Symbol.toStringTag]: "Promise",
  };
  return lazy;
}

function Load({ source, children }: { source: DataSource; children: ReactNode }) {
  const [params] = useSearchParams();
  const forced = forcedStateOf(params);
  const online = useOnline();
  const { dataset, load } = useMemo(() => {
    const load = { failed: false };
    const dataset = startWhenRead(() =>
      forceState(source, forced)
        .load()
        .catch((error: unknown) => {
          load.failed = true;
          throw error;
        }),
    );
    return { dataset, load };
  }, [source, forced]);
  const value = useMemo(() => ({ dataset, health: healthOf(forced, online) }), [dataset, forced, online]);

  useEffect(() => {
    const onOnline = () => {
      if (load.failed) retryData();
    };
    window.addEventListener("online", onOnline);
    return () => {
      window.removeEventListener("online", onOnline);
    };
  }, [load]);

  return <DataContext value={value}>{children}</DataContext>;
}
