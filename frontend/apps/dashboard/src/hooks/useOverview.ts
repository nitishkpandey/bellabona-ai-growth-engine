import { useCallback, useEffect, useRef, useState } from "react";

import { fetchOverview, OverviewError } from "../features/overview/api";
import type { Overview, Problem } from "../features/overview/api";

const PATIENCE_MS = 10_000;

export interface OverviewState {
  overview: Overview | null;
  checkedAt: Date | null;
  problem: Problem | null;
}

/**
 * Loads the overview, and again when the person comes back to the tab. One answer replaces
 * everything at once, so numbers of two selections are never on the page together.
 */
export function useOverview() {
  const [state, setState] = useState<OverviewState>({
    overview: null,
    checkedAt: null,
    problem: null,
  });
  const latest = useRef<AbortController | null>(null);

  const reload = useCallback(async () => {
    latest.current?.abort();
    const mine = new AbortController();
    latest.current = mine;
    const timer = setTimeout(() => mine.abort(), PATIENCE_MS);
    try {
      const overview = await fetchOverview(mine.signal);
      if (latest.current === mine) setState({ overview, checkedAt: new Date(), problem: null });
    } catch (error) {
      if (latest.current !== mine) return; // A newer request has taken over.
      const problem = error instanceof OverviewError ? error.problem : "failed";
      // Numbers may stay after a lost connection, but not after the access has ended.
      setState((before) =>
        problem === "failed"
          ? { ...before, problem }
          : { overview: null, checkedAt: null, problem },
      );
    } finally {
      clearTimeout(timer);
    }
  }, []);

  useEffect(() => {
    const whenVisible = () => {
      if (!document.hidden) void reload();
    };
    const whenRestored = (event: PageTransitionEvent) => {
      if (event.persisted) void reload();
    };
    void reload();
    document.addEventListener("visibilitychange", whenVisible);
    window.addEventListener("pageshow", whenRestored);
    return () => {
      latest.current?.abort();
      latest.current = null;
      document.removeEventListener("visibilitychange", whenVisible);
      window.removeEventListener("pageshow", whenRestored);
    };
  }, [reload]);

  return { state, reload };
}
