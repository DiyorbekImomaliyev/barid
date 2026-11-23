import { LoaderCircle, Monitor, Moon, Sun } from "lucide-react";
import { Suspense, useEffect, useRef } from "react";
import { Link, NavLink, Outlet, useLocation, useNavigate } from "react-router";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Kbd } from "@/components/ui/kbd";
import { Segmented } from "@/components/ui/segmented";
import { Select } from "@/components/ui/select";
import { ErrorState, Skeleton } from "@/components/ui/states";
import { Tip, TooltipProvider } from "@/components/ui/tooltip";
import { Wordmark } from "@/components/wordmark";
import { useDataset } from "@/data/hooks";
import { cn } from "@/lib/cn";
import { formatCompact, formatMs } from "@/lib/format";
import { setTheme, useTheme, type ThemeChoice } from "@/lib/theme";
import type { LoadProgress } from "@/relate/types";

import { NAV } from "./nav";

const PHASES: Record<LoadProgress["phase"], string> = {
  engine: "Starting Relate (WebAssembly)",
  download: "Downloading the store bundle",
  schema: "Applying the Barid graph type",
  load: "Loading entities and relationships",
  seal: "Reopening the store read-only",
  ready: "Ready",
};

function typing(target: EventTarget | null) {
  return target instanceof HTMLElement && (target.isContentEditable || /^(INPUT|TEXTAREA|SELECT)$/.test(target.tagName));
}

export function Shell() {
  const navigate = useNavigate();
  const { pathname } = useLocation();
  const main = useRef<HTMLElement>(null);
  const { status } = useDataset();

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (event.metaKey || event.ctrlKey || event.altKey || typing(event.target)) return;
      const item = NAV[Number(event.key) - 1];
      if (item) void navigate(item.to);
    };
    addEventListener("keydown", onKey);
    return () => removeEventListener("keydown", onKey);
  }, [navigate]);

  useEffect(() => {
    const view = NAV.find((n) => (n.to === "/" ? pathname === "/" : pathname.startsWith(n.to)));
    document.title = view && view.to !== "/" ? `${view.label} · Barid` : "Barid · Building cooling twin";
  }, [pathname]);

  return (
    <TooltipProvider delayDuration={250}>
      <button
        type="button"
        onClick={() => main.current?.focus()}
        className="sr-only z-50 rounded-md bg-accent px-3 py-2 text-accent-fg focus:not-sr-only focus:fixed focus:top-3 focus:left-3"
      >
        Skip to content
      </button>
      <div className="md:grid md:grid-cols-[232px_minmax(0,1fr)]" data-engine={status}>
        <aside className="sticky top-0 hidden h-dvh flex-col border-r border-border bg-surface md:flex">
          <Link to="/" className="mx-3 mt-3.5 mb-3 rounded-md px-1 py-1" aria-label="Barid overview">
            <Wordmark />
          </Link>
          <div className="px-3">
            <DatasetSwitcher />
          </div>
          <nav aria-label="Views" className="mt-4 flex flex-col gap-0.5 px-3">
            {NAV.map((item, i) => (
              <NavLink
                key={item.to}
                to={item.to}
                end={item.to === "/"}
                className={({ isActive }) =>
                  cn(
                    "group flex h-8 items-center gap-2.5 rounded-md px-2 text-sm text-fg-2 transition-colors hover:bg-surface-2 hover:text-fg",
                    isActive && "bg-surface-2 font-medium text-fg",
                  )
                }
              >
                <item.icon className="size-4 shrink-0" aria-hidden />
                <span className="truncate">{item.label}</span>
                <Kbd className="ml-auto opacity-0 transition-opacity group-hover:opacity-100">{i + 1}</Kbd>
              </NavLink>
            ))}
          </nav>
          <div className="mt-auto flex flex-col gap-3 p-3">
            <EngineStatus />
            <div className="flex items-center justify-between gap-2 px-1">
              <span className="text-xs text-fg-3">Theme</span>
              <ThemeSwitch />
            </div>
          </div>
        </aside>

        <div className="min-w-0">
          <header className="sticky top-0 z-30 flex h-12 items-center justify-between gap-3 border-b border-border bg-bg/85 px-4 backdrop-blur-md md:hidden">
            <Link to="/" aria-label="Barid overview">
              <Wordmark />
            </Link>
            <div className="flex items-center gap-1.5">
              <EngineDot />
              <ThemeCycle />
            </div>
          </header>
          <main
            id="main"
            ref={main}
            tabIndex={-1}
            className="mx-auto w-full max-w-[1440px] px-4 pt-5 pb-28 outline-none md:px-8 md:pt-7 md:pb-12"
          >
            <LoadPanel />
            <Suspense fallback={<ViewSkeleton />}>
              <Outlet />
            </Suspense>
          </main>
        </div>
      </div>

      <nav
        aria-label="Views"
        className="fixed inset-x-0 bottom-0 z-30 grid grid-cols-5 border-t border-border bg-surface/95 pb-[env(safe-area-inset-bottom)] backdrop-blur-md md:hidden"
      >
        {NAV.map((item) => (
          <NavLink
            key={item.to}
            to={item.to}
            end={item.to === "/"}
            className={({ isActive }) =>
              cn(
                "flex h-14 flex-col items-center justify-center gap-1 text-[11px] font-medium text-fg-3",
                isActive && "text-accent-text",
              )
            }
          >
            <item.icon className="size-[18px]" aria-hidden />
            {item.short}
          </NavLink>
        ))}
      </nav>
    </TooltipProvider>
  );
}

function DatasetSwitcher() {
  const { datasets, selected, select, manifest } = useDataset();
  if (datasets.length > 1 && selected) {
    return (
      <Select
        label="Store"
        value={selected}
        onChange={select}
        className="w-full"
        options={datasets.map((d) => ({
          value: d.id,
          label: d.title,
          hint: d.simulated ? "simulated" : undefined,
        }))}
      />
    );
  }
  const title = manifest?.title ?? datasets[0]?.title;
  return (
    <div className="flex h-8 items-center gap-2 rounded-md border border-border bg-surface-2/60 px-2.5 text-sm">
      {title ? <span className="truncate text-fg">{title}</span> : <Skeleton className="h-3.5 w-28" />}
    </div>
  );
}

function ThemeSwitch() {
  const { choice } = useTheme();
  return (
    <Segmented<ThemeChoice>
      label="Theme"
      size="sm"
      value={choice}
      onChange={setTheme}
      options={[
        { value: "system", label: <Monitor />, title: "Follow the system theme" },
        { value: "light", label: <Sun />, title: "Light theme" },
        { value: "dark", label: <Moon />, title: "Dark theme" },
      ]}
    />
  );
}

const NEXT_THEME: Record<ThemeChoice, ThemeChoice> = { system: "light", light: "dark", dark: "system" };
const THEME_LABEL: Record<ThemeChoice, string> = { system: "System theme", light: "Light theme", dark: "Dark theme" };

function ThemeCycle() {
  const { choice } = useTheme();
  const Icon = { system: Monitor, light: Sun, dark: Moon }[choice];
  return (
    <Button
      variant="ghost"
      size="icon"
      onClick={() => setTheme(NEXT_THEME[choice])}
      aria-label={`${THEME_LABEL[choice]}; switch to ${THEME_LABEL[NEXT_THEME[choice]].toLowerCase()}`}
    >
      <Icon />
    </Button>
  );
}

function statusColour(status: string) {
  return status === "ready" ? "bg-good" : status === "error" ? "bg-critical" : "bg-accent animate-pulse";
}

function EngineDot() {
  const { status, info } = useDataset();
  const label =
    status === "ready" && info
      ? `Relate ready: ${formatCompact(info.nodes)} nodes, ${info.mode === "opfs" ? "read-only store" : "guarded in-memory store"}`
      : status === "error"
        ? "Relate failed to load"
        : "Loading Relate";
  return (
    <Tip content={label}>
      <span tabIndex={0} role="img" aria-label={label} className="flex size-8 items-center justify-center rounded-md">
        <span className={cn("size-2 rounded-full", statusColour(status))} />
      </span>
    </Tip>
  );
}

function EngineStatus() {
  const { status, info, progress } = useDataset();
  return (
    <div className="rounded-md border border-border bg-surface-2/50 p-3 text-xs" aria-live="polite">
      <div className="flex items-center gap-2 font-medium text-fg">
        <span className={cn("size-2 shrink-0 rounded-full", statusColour(status))} aria-hidden />
        {status === "ready" ? "Relate, in your browser" : status === "error" ? "Relate failed to load" : "Loading Relate…"}
      </div>
      <dl className="mt-2 grid grid-cols-[auto_minmax(0,1fr)] gap-x-3 gap-y-1 text-fg-3">
        <dt>Engine</dt>
        <dd className="truncate text-fg-2">{info?.engine ?? `Relate ${__RELATE_WASM_VERSION__}`} · WASM</dd>
        <dt>Store</dt>
        <dd className="truncate text-fg-2">
          {info ? (
            <Tip
              content={
                info.mode === "opfs"
                  ? "Loaded into browser storage (OPFS), then reopened read-only: the engine itself refuses writes."
                  : `Browser storage (OPFS) was not usable, so the store is in memory behind a read-only guard; any write reloads it.${info.fallbackReason ? ` (${info.fallbackReason})` : ""}`
              }
            >
              <span tabIndex={0} className="cursor-help underline decoration-dotted underline-offset-2">
                {info.mode === "opfs" ? "OPFS, read-only" : "In memory, guarded"}
              </span>
            </Tip>
          ) : status === "loading" && progress ? (
            PHASES[progress.phase]
          ) : (
            "–"
          )}
        </dd>
        <dt>Graph</dt>
        <dd className="tabular truncate text-fg-2">
          {info ? `${formatCompact(info.nodes)} nodes · ${formatCompact(info.relationships)} rels` : "–"}
        </dd>
        <dt>Ready in</dt>
        <dd className="tabular truncate text-fg-2">
          {info ? `${formatMs(info.totalMs)}${info.restored ? " (cached)" : ""}` : "–"}
        </dd>
      </dl>
    </div>
  );
}

function LoadPanel() {
  const { status, progress, error, retry, manifest } = useDataset();
  if (status === "error") {
    return (
      <div className="mb-6 rounded-lg border border-border bg-surface shadow-sm">
        <ErrorState title="The store could not be loaded" error={error} onRetry={retry}>
          Relate runs entirely in this tab. A very old browser, or one that blocks WebAssembly or workers, cannot run it.
        </ErrorState>
      </div>
    );
  }
  if (status !== "loading") return null;
  const phase = progress?.phase ?? "engine";
  const fraction =
    phase === "load" && progress?.total ? progress.done / progress.total : ({ engine: 0.04, download: 0.1, schema: 0.14, seal: 0.97, ready: 1, load: 0.15 }[phase]);
  return (
    <div role="status" className="mb-6 overflow-hidden rounded-lg border border-border bg-surface shadow-sm">
      <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-1 px-4 py-3">
        <div className="flex min-w-0 items-center gap-2.5 text-sm">
          <LoaderCircle className="size-4 shrink-0 animate-spin text-accent-text" aria-hidden />
          <span className="font-medium text-fg">{PHASES[phase]}</span>
          {phase === "load" && progress ? (
            <span className="tabular text-fg-3">
              {formatCompact(progress.done)} / {formatCompact(progress.total)}
            </span>
          ) : null}
        </div>
        <span className="text-xs text-fg-3">
          {manifest ? (
            <>
              {manifest.title} · {formatCompact(manifest.counts.nodes)} nodes{" "}
              {manifest.simulated ? <Badge tone="info">simulated</Badge> : null}
            </>
          ) : (
            "Relate runs locally; nothing is sent anywhere."
          )}
        </span>
      </div>
      <div className="h-0.5 bg-surface-3">
        <div className="h-full bg-accent transition-[width] duration-300" style={{ width: `${String(Math.round(fraction * 100))}%` }} />
      </div>
    </div>
  );
}

function ViewSkeleton() {
  return (
    <div className="flex flex-col gap-4" aria-hidden>
      <Skeleton className="h-7 w-56" />
      <Skeleton className="h-4 w-96 max-w-full" />
      <div className="mt-2 grid grid-cols-2 gap-3 lg:grid-cols-4">
        {[0, 1, 2, 3].map((i) => (
          <Skeleton key={i} className="h-24 rounded-lg" />
        ))}
      </div>
      <Skeleton className="h-80 rounded-lg" />
    </div>
  );
}
