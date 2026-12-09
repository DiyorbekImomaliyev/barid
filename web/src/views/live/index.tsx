import { CircleAlert, Pause, Play, Plug, Radio, RadioTower, RotateCcw } from "lucide-react";
import { useEffect, useState, type ReactNode, type SyntheticEvent } from "react";
import { useNavigate, useSearchParams } from "react-router";

import { LIVE_SITES } from "@/app/nav";
import { StoreCard } from "@/components/finding-card";
import { RunChip } from "@/components/query-chip";
import { Button } from "@/components/ui/button";
import { InfoMark, Pop } from "@/components/ui/popover";
import { EmptyState, Skeleton } from "@/components/ui/states";
import { parseCard } from "@/data/contract";
import { bundleFile } from "@/data/fields/bundle";
import { useScreenReady, type Read } from "@/data/fields/today";
import { useSite } from "@/data/prefs";
import { useOnline } from "@/data/use-data";
import { dayTime, int, time } from "@/lib/format";
import type { CatalogQuery, Row, RunResult } from "@/relate/types";

import { AddressError, liveOrigin, servedHere, storeAddress, storedAddress } from "./connect";
import { COUNTERS, lagWords, postedUpTo, recordingOf, viewOf, type LiveView, type Recording } from "./model";
import { useConnected } from "./use-connected";

/** One recorded commit a beat: slow enough to read the counters move. */
const FRAME_MS = 1_500;

/** The commands that make the screen live on the visitor's machine (`make live-serve`), and the page to open. */
const SERVE = "make live-serve";
const PAGE = "cd web && npm run dev";
const OPEN = "http://localhost:5173/#/live?live=http://127.0.0.1:7474";

interface Files {
  recording: Recording;
  state: CatalogQuery;
  inbox: CatalogQuery;
}

/** The recorded run and the two catalogue statements, from the campus bundle: one small file and the catalogue. */
function useFiles(): Read<Files> {
  const [read, setRead] = useState<Read<Files>>({ phase: "loading" });
  useEffect(() => {
    let live = true;
    Promise.all([bundleFile("live-run.json"), bundleFile("catalog.json")]).then(
      ([run, catalog]) => {
        if (!live) return;
        try {
          const queries = (catalog as { queries: CatalogQuery[] }).queries;
          const find = (id: string) => {
            const q = queries.find((x) => x.id === id);
            if (!q) throw new Error(`The campus catalogue has no ${id}.`);
            return q;
          };
          setRead({ phase: "ready", value: { recording: recordingOf(run), state: find("web_live_state"), inbox: find("agent_inbox") } });
        } catch (error) {
          setRead({ phase: "error", error: error instanceof Error ? error : new Error(String(error)) });
        }
      },
      (error: unknown) => {
        if (live) setRead({ phase: "error", error: error instanceof Error ? error : new Error(String(error)) });
      },
    );
    return () => {
      live = false;
    };
  }, []);
  return read;
}

/** Wall time, ticking, so a lag counts up between commits. */
function useNowTick(ms = 200): number {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    const id = setInterval(() => setNow(Date.now()), ms);
    return () => {
      clearInterval(id);
    };
  }, [ms]);
  return now;
}

const when = (d: Date | null) => (d ? dayTime(d) : "–");

function Gauge({ view, recorded, chip }: { view: LiveView | null; recorded: boolean; chip: ReactNode }) {
  const now = useNowTick();
  const lag = view?.committedAt == null ? null : now - view.committedAt;
  const derive = view?.watermark && view.derivedTo ? view.watermark.getTime() - view.derivedTo.getTime() : null;
  return (
    <section aria-label="How far the live twin has got" className="flex flex-col gap-3 rounded-(--radius-md) border border-border bg-surface px-4 py-4">
      <div className="flex flex-wrap items-end gap-x-8 gap-y-3">
        <div className="flex flex-col gap-0.5">
          <span className="type-copy-12 text-text-2">Commit lag{recorded ? ", as played" : ""}</span>
          <span className="type-display-32 tabular text-text" data-commit-lag>
            {lag === null ? "–" : lagWords(lag)}
          </span>
        </div>
        <div className="flex flex-col gap-0.5">
          <span className="type-copy-12 text-text-2">Derive lag</span>
          <span className="type-heading-20 tabular text-text" data-derive-lag>
            {derive === null ? "–" : lagWords(derive)}
          </span>
        </div>
      </div>
      <dl className="grid grid-cols-[auto_1fr] gap-x-3 gap-y-0.5 type-copy-13">
        <dt className="text-text-2">Watermark</dt>
        <dd className="tabular text-text" data-watermark>
          {when(view?.watermark ?? null)}
        </dd>
        <dt className="text-text-2">Clock</dt>
        <dd className="tabular text-text" data-clock-reading>
          {when(view?.clock ?? null)}
        </dd>
      </dl>
      {chip}
    </section>
  );
}

function Counters({ view, meanings }: { view: LiveView | null; meanings: Record<string, string> }) {
  return (
    <ul aria-label="Counters of the live run" className="flex flex-wrap gap-2">
      {COUNTERS.map(({ key, label }) => (
        <li key={key}>
          <Pop
            label={label}
            trigger={
              <button
                type="button"
                data-counter={key}
                className="inline-flex h-(--control) items-center gap-1.5 rounded-(--radius-md) border border-border px-2.5 hover:bg-hover data-[state=open]:border-accent"
              >
                <span className="type-label-14 tabular text-text">{int(view?.counts[key] ?? 0)}</span>
                <span className="type-copy-12 text-text-2">{label}</span>
              </button>
            }
          >
            <p className="type-copy-13 text-text">{meanings[key] ?? label}</p>
          </Pop>
        </li>
      ))}
    </ul>
  );
}

function Cards({ rows }: { rows: readonly Row[] }) {
  if (!rows.length) return <p className="type-copy-13 text-text-2">No card yet: the rules run on the readings before the watermark.</p>;
  return (
    <ul className="flex flex-col gap-3">
      {rows.map((row) => {
        const card = parseCard(row);
        return (
          <li key={card.id}>
            <StoreCard item={{ card, place: null }} />
          </li>
        );
      })}
    </ul>
  );
}

/** The connect field stays out of sight until asked for: the screen plays a recording and says so. */
function ConnectBox({ onConnect }: { onConnect: (origin: URL) => void }) {
  const [open, setOpen] = useState(false);
  if (!open) {
    return (
      <Button size="sm" variant="secondary" icon={<Plug aria-hidden className="size-(--icon-sm)" />} onClick={() => setOpen(true)} className="w-fit">
        Connect a live store on this machine
      </Button>
    );
  }
  return <ConnectForm initial="http://127.0.0.1:7474" onConnect={onConnect} />;
}

function ConnectForm({ initial, onConnect }: { initial: string; onConnect: (origin: URL) => void }) {
  const [text, setText] = useState(initial);
  const [refused, setRefused] = useState<string | null>(null);
  const submit = (e: SyntheticEvent) => {
    e.preventDefault();
    try {
      onConnect(liveOrigin(text));
      setRefused(null);
    } catch (error) {
      setRefused(error instanceof AddressError ? error.message : String(error));
    }
  };
  return (
    <form onSubmit={submit} className="flex flex-wrap items-center gap-2" aria-label="Connect to a live store on this machine">
      <label className="flex h-(--control) w-72 items-center gap-2 rounded-(--radius-md) border border-border bg-surface px-2.5 focus-within:border-border-strong max-tablet:w-full">
        <Plug aria-hidden className="size-(--icon) text-text-3" />
        <input
          autoFocus
          value={text}
          onChange={(e) => setText(e.currentTarget.value)}
          aria-label="Live store address"
          placeholder="http://127.0.0.1:7474"
          className="min-w-0 flex-1 bg-transparent type-mono-12 text-text outline-none placeholder:text-text-3"
        />
      </label>
      <Button type="submit" size="sm">
        Connect
      </Button>
      {refused ? (
        <p role="alert" className="w-full type-copy-12 text-text-2">
          {refused}
        </p>
      ) : null}
    </form>
  );
}

/** How to see the live twin itself: the two commands and the page, behind a click. */
function MakeItLive() {
  return (
    <Pop
      label="Make it live on your machine"
      wide
      trigger={
        <button type="button" className="inline-flex h-(--control-sm) items-center gap-1.5 rounded-(--radius-md) px-2 type-label-13 text-text-2 hover:bg-hover hover:text-text">
          <Radio aria-hidden className="size-(--icon-sm)" />
          Make it live on your machine
        </button>
      }
    >
      <p className="type-copy-13 text-text">Two commands from a copy of the repository, then open the page:</p>
      <pre className="rounded-(--radius-sm) bg-bg p-2 type-mono-12 whitespace-pre-wrap text-text-2">{`${SERVE}\n${PAGE}\n${OPEN}`}</pre>
      <p className="type-copy-12 text-text-2">
        The first replays the scene into a live twin and serves its store read-only on 127.0.0.1 (no broker needed; <span className="type-mono-12">make live</span> runs
        the same over MQTT). More in <span className="type-mono-12">docs/architecture.md</span>, The live path.
      </p>
    </Pop>
  );
}

/** The first commit that posts a card: the recording opens there, so a card is on screen at once. */
function firstCard(rec: Recording): number {
  const at = rec.frames.findIndex((f) => f.posted.length > 0);
  return at < 0 ? 0 : at;
}

/** `?frame=last` (or a commit's number) opens the recording there, paused: a state to photograph or check. */
function startFrame(param: string | null, last: number): number | null {
  if (param === "last") return last;
  const n = Number(param);
  return param && Number.isInteger(n) && n >= 1 ? Math.min(n - 1, last) : null;
}

function Recorded({ files, meanings }: { files: Files; meanings: Record<string, string> }) {
  const { recording } = files;
  const last = recording.frames.length - 1;
  const [params] = useSearchParams();
  const [start] = useState(() => startFrame(params.get("frame"), last));
  const [index, setIndex] = useState(start ?? firstCard(recording));
  const [playing, setPlaying] = useState(start === null);
  const [playedAt, setPlayedAt] = useState(() => Date.now());
  useEffect(() => {
    if (!playing || index >= last) return;
    const id = setTimeout(() => {
      setIndex((i) => i + 1);
      setPlayedAt(Date.now());
    }, FRAME_MS);
    return () => {
      clearTimeout(id);
    };
  }, [playing, index, last]);
  const frame = recording.frames[Math.min(index, last)];
  const view = frame ? viewOf(frame, playedAt) : null;
  const ended = index >= last;
  return (
    <>
      <div className="flex flex-wrap items-center gap-2">
        <span data-mode="recorded" className="inline-flex h-5 items-center rounded-(--radius-full) bg-overlay px-2 type-label-12 text-text-2">
          Recorded run of the live twin, simulated feed
        </span>
        <InfoMark label="About this run">
          <p className="type-copy-13 text-text">{recording.scene.title}.</p>
          <p className="type-copy-12 text-text-2">{recording.scene.note}</p>
          <p className="type-copy-12 text-text-2">
            Written by <span className="type-mono-12">make web-data</span> from a replay of the scene through a fresh live twin ({int(recording.messages)} readings).
          </p>
        </InfoMark>
        <span className="type-copy-12 text-text-2 tabular" aria-live="polite">
          Commit {String(Math.min(index, last) + 1)} of {String(last + 1)}
        </span>
        <span className="flex-1" />
        <Button size="sm" variant="ghost" icon={playing && !ended ? <Pause aria-hidden className="size-(--icon-sm)" /> : <Play aria-hidden className="size-(--icon-sm)" />} onClick={() => setPlaying((p) => !p)} disabled={ended}>
          {playing && !ended ? "Pause" : "Play"}
        </Button>
        <Button
          size="sm"
          variant="ghost"
          icon={<RotateCcw aria-hidden className="size-(--icon-sm)" />}
          onClick={() => {
            setIndex(0);
            setPlayedAt(Date.now());
            setPlaying(true);
          }}
        >
          Restart
        </Button>
        <MakeItLive />
      </div>
      <Gauge
        view={view}
        recorded
        chip={
          <RunChip
            query={files.state.id}
            params={{ site: recording.scene.site }}
            label="Live state"
            title={files.state.title}
            statement={files.state.statement}
            where="a recording: the live twin's rows, played back"
            run={null}
            failed="A recording runs nothing: each commit on screen is the row this statement returned when the live twin committed it."
            className="w-fit"
          />
        }
      />
      <Counters view={view} meanings={meanings} />
      <section aria-labelledby="live-cards" className="flex flex-col gap-2">
        <h2 id="live-cards" className="flex h-8 items-center type-label-14 text-text">
          Cards as they arrive
        </h2>
        <Cards rows={postedUpTo(recording, index)} />
      </section>
    </>
  );
}

function Connected({ origin, files, meanings, onDisconnect }: { origin: URL; files: Files; meanings: Record<string, string>; onDisconnect: () => void }) {
  const online = useOnline();
  const [paused, setPaused] = useState(false);
  const live = useConnected(origin, files, paused);
  const view = live.state ? viewOf(live.state.rows[0] ?? {}, committedOf(live.state)) : null;
  return (
    <>
      <div className="flex flex-wrap items-center gap-2">
        <span data-mode="connected" className="inline-flex h-5 items-center rounded-(--radius-full) bg-overlay px-2 type-label-12 text-text-2">
          {live.connected ? `Connected to ${origin.host}` : "Not connected"}
        </span>
        {!online ? <span className="type-copy-12 text-text-2">Offline: connected mode needs this machine&rsquo;s network.</span> : null}
        <span className="flex-1" />
        {live.connected ? (
          <Button size="sm" variant="ghost" icon={paused ? <Play aria-hidden className="size-(--icon-sm)" /> : <Pause aria-hidden className="size-(--icon-sm)" />} onClick={() => setPaused((p) => !p)}>
            {paused ? "Resume" : "Pause"}
          </Button>
        ) : null}
        <Button size="sm" variant="ghost" onClick={onDisconnect}>
          Play the recording
        </Button>
      </div>
      {live.failed && !live.connected ? (
        <p role="status" className="type-copy-13 text-text-2">
          Not connected: no live store answered at {origin.host}. {live.retry ? <button type="button" onClick={live.retry} className="text-accent hover:underline">Try again</button> : null}
        </p>
      ) : null}
      <Gauge
        view={view}
        recorded={false}
        chip={
          <RunChip
            query={files.state.id}
            params={{ site: files.recording.scene.site }}
            label="Live state"
            title={files.state.title}
            statement={files.state.statement}
            where={`run on the live store at ${origin.host}, over HTTP`}
            run={live.state}
            failed={live.failed ?? undefined}
            footer={live.answeredAt ? <span>· answered {time(new Date(live.answeredAt))}</span> : null}
            className="w-fit"
          />
        }
      />
      <Counters view={view} meanings={meanings} />
      <section aria-labelledby="live-cards" className="flex flex-col gap-2">
        <h2 id="live-cards" className="flex h-8 items-center type-label-14 text-text">
          Cards as they arrive
        </h2>
        <Cards rows={live.cards} />
      </section>
    </>
  );
}

/** When the live twin last committed, from the state row (UTC). */
function committedOf(run: RunResult): number | null {
  const text = run.rows[0]?.committed_at;
  if (typeof text !== "string") return null;
  const at = Date.parse(text.replace(/\[.*\]$/, ""));
  return Number.isNaN(at) ? null : at;
}

/** The address the page was opened with (`?live=`) or kept for this session; only on a page served from this machine. */
function useAddress(): [URL | null, (origin: URL | null) => void, string | null] {
  const [params] = useSearchParams();
  const asked = params.get("live");
  const [origin, setOrigin] = useState<URL | null>(() => {
    if (!servedHere()) return null;
    try {
      return liveOrigin(asked ?? storedAddress() ?? "");
    } catch {
      return null;
    }
  });
  const refused = (() => {
    if (!asked) return null;
    if (!servedHere()) return "This page is not served from your machine, so it does not ask a live store: it plays the recording.";
    try {
      liveOrigin(asked);
      return null;
    } catch (error) {
      return error instanceof Error ? error.message : String(error);
    }
  })();
  const set = (next: URL | null) => {
    storeAddress(next);
    setOrigin(next);
  };
  useEffect(() => {
    if (origin) storeAddress(origin);
  }, [origin]);
  return [origin, set, refused];
}

/** A site with no recorded run says so, and offers the one there is. */
function NoRun() {
  const navigate = useNavigate();
  return (
    <div className="rounded-(--radius-md) border border-border bg-surface">
      <EmptyState
        icon={RadioTower}
        title="No live run for the hotel"
        body="Barid recorded a live run of the campus only."
        action={
          <Button
            variant="secondary"
            onClick={() => {
              void navigate("/live?site=campus");
            }}
          >
            Open the campus&rsquo;s live run
          </Button>
        }
      />
    </div>
  );
}

/**
 * The live twin: a live store served on this machine, polled through the catalogue's statements, or its recorded run.
 * Only the campus has a recorded run (`LIVE_SITES`); on the hotel the page says so instead of playing the campus's.
 */
export function Live() {
  const files = useFiles();
  const recorded = LIVE_SITES.includes(useSite());
  const [origin, setOrigin, refused] = useAddress();
  useScreenReady(files.phase !== "loading");
  const meanings = files.phase === "ready" ? ((files.value.state.meta.returns ?? {}) as Record<string, string>) : {};
  return (
    <div className="min-h-0 flex-1 overflow-y-auto">
      <div className="mx-auto flex max-w-(--content-max) flex-col gap-5 px-6 pt-5 pb-12 max-tablet:px-4">
        <header className="flex flex-col gap-1">
          <h1 className="type-heading-24 text-text">Live twin</h1>
          <p className="max-w-(--measure) type-copy-14 text-text-2">Every reading before the watermark is in the graph.</p>
        </header>
        {refused ? (
          <p role="status" className="type-copy-13 text-text-2">
            {refused}
          </p>
        ) : null}
        {servedHere() && !origin ? <ConnectBox onConnect={setOrigin} /> : null}
        {files.phase === "loading" ? (
          <div role="status" aria-busy="true" aria-label="Loading the live twin" className="flex flex-col gap-3">
            <Skeleton className="h-40 w-full" />
            <Skeleton className="h-24 w-full" />
          </div>
        ) : null}
        {files.phase === "error" ? (
          <EmptyState level={2} alert icon={CircleAlert} title="Barid could not load the live twin's run" body={`${files.error.message} Nothing was changed.`} />
        ) : null}
        {files.phase === "ready" ? (
          origin ? (
            <Connected origin={origin} files={files.value} meanings={meanings} onDisconnect={() => setOrigin(null)} />
          ) : recorded ? (
            <Recorded files={files.value} meanings={meanings} />
          ) : (
            <NoRun />
          )
        ) : null}
      </div>
    </div>
  );
}
