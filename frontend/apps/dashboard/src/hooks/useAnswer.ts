import { useCallback, useEffect, useRef, useState } from "react";

import { AnswerError, ask } from "../features/staffApi";
import type { Frame, Problem } from "../features/staffApi";

const PATIENCE_MS = 10_000;

export interface AnswerState<T> {
  answer: T | null;
  checkedAt: Date | null;
  problem: Problem | null;
}

/**
 * Loads one address, and again when the person comes back to the tab. One answer replaces
 * everything at once, so facts of two selections are never on the page together. Another
 * `language` asks again and leaves the page, with all that was typed, as it is.
 */
export function useAnswer<T extends Frame>(url: string, list: keyof T, language: string) {
  const [state, setState] = useState<AnswerState<T>>({
    answer: null,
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
      const answer = await ask<T>(url, list, mine.signal);
      if (latest.current === mine) setState({ answer, checkedAt: new Date(), problem: null });
    } catch (error) {
      if (latest.current !== mine) return; // A newer request has taken over.
      const problem = error instanceof AnswerError ? error.problem : "failed";
      // Facts may stay after a lost connection, but not after the access has ended.
      setState((before) =>
        problem === "failed" ? { ...before, problem } : { answer: null, checkedAt: null, problem },
      );
    } finally {
      clearTimeout(timer);
    }
  }, [url, list, language]);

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

  return { ...state, reload };
}
