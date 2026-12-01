import { useEffect, useMemo, type ReactNode } from "react";
import { useSearchParams } from "react-router";

import { bundleReader } from "@/data/fields/bundle";
import { composeSource, once } from "@/data/fields/compose";
import type { DataSource } from "@/data/source";
import { fixtureReader } from "@/data/source-fixture";
import { relateReader } from "@/data/source-wasm";
import { forcedStateOf, forceState, healthOf } from "@/data/states";
import { DataContext, retryData, useLoadGeneration, useOnline } from "@/data/use-data";

/**
 * The app's data source: each field from where its registry entry says (a fixture, a catalogue query in the browser's
 * Relate engine, or a file of the bundle), loaded once and shared by every screen. Each load gets fresh readers, so a
 * retry after a failure fetches again instead of replaying it.
 */
const appSource = once({ load: () => composeSource({ fixture: fixtureReader(), relate: relateReader(), bundle: bundleReader() }).load() });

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

function Load({ source, children }: { source: DataSource; children: ReactNode }) {
  const [params] = useSearchParams();
  const forced = forcedStateOf(params);
  const online = useOnline();
  const dataset = useMemo(() => forceState(source, forced).load(), [source, forced]);
  const value = useMemo(() => ({ dataset, health: healthOf(forced, online) }), [dataset, forced, online]);

  useEffect(() => {
    let failed = false;
    dataset.catch(() => {
      failed = true;
    });
    const onOnline = () => {
      if (failed) retryData();
    };
    window.addEventListener("online", onOnline);
    return () => {
      window.removeEventListener("online", onOnline);
    };
  }, [dataset]);

  return <DataContext value={value}>{children}</DataContext>;
}
