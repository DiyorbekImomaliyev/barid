import { useEffect, useState } from "react";

import type { CatalogQuery, Row, RunResult } from "@/relate/types";

import { runOver } from "./connect";
import { newestCards, type Recording } from "./model";

/** How often the screen asks the live store how far it has got. */
export const POLL_MS = 1_500;

/** The newest cards shown, and how many of the inbox's cards a read brings to choose them from. */
const NEWEST = 5;
const INBOX_LIMIT = 500;

export interface Connected {
  connected: boolean;
  state: RunResult | null;
  cards: Row[];
  /** Wall time of the last answer, epoch ms. */
  answeredAt: number | null;
  /** Why the last poll failed; polling stops until `retry`. */
  failed: string | null;
  retry: (() => void) | null;
}

/**
 * Poll a live store on this machine: `web_live_state` every `POLL_MS`, and the inbox (`agent_inbox`) again whenever
 * the rules have run further (`derived_to` moved). A failed poll stops the polling and says "not connected"; nothing
 * is logged. Paused, nothing is asked.
 */
export function useConnected(origin: URL, files: { state: CatalogQuery; inbox: CatalogQuery; recording: Recording }, paused: boolean): Connected {
  const [state, setState] = useState<RunResult | null>(null);
  const [cards, setCards] = useState<Row[]>([]);
  const [answeredAt, setAnsweredAt] = useState<number | null>(null);
  const [failed, setFailed] = useState<string | null>(null);
  const [attempt, setAttempt] = useState(0);
  const site = files.recording.scene.site;

  useEffect(() => {
    if (paused || failed) return;
    // Read through a function after each await: the cleanup ends it while a request is out.
    let live = true;
    const alive = () => live;
    let derived: unknown = undefined;
    let timer: ReturnType<typeof setTimeout> | undefined;
    const poll = async () => {
      try {
        const latest = await runOver(origin, files.state, { site });
        if (!alive()) return;
        setState(latest);
        setAnsweredAt(Date.now());
        const now = latest.rows[0]?.derived_to;
        if (now !== derived) {
          derived = now;
          const inbox = await runOver(origin, files.inbox, { building: null, limit: INBOX_LIMIT });
          if (alive()) setCards(newestCards(inbox.rows, NEWEST));
        }
        if (alive()) timer = setTimeout(() => void poll(), POLL_MS);
      } catch (error) {
        if (alive()) setFailed(error instanceof Error ? error.message : String(error));
      }
    };
    void poll();
    return () => {
      live = false;
      clearTimeout(timer);
    };
  }, [origin, files.state, files.inbox, site, paused, failed, attempt]);

  return {
    connected: state !== null && failed === null,
    state,
    cards,
    answeredAt,
    failed,
    retry: failed
      ? () => {
          setFailed(null);
          setAttempt((n) => n + 1);
        }
      : null,
  };
}
