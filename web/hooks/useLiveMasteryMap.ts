"use client";

import { useEffect } from "react";

import { fetchMasteryTopic, type MasteryTopic } from "@/lib/learning-api";
import { LIVE_MAP_POLL_MS, mergeLiveMap } from "@/lib/mastery-live-map";

/**
 * Keep a mastery map's scores in step with the server, without a reload.
 *
 * The activity socket is the primary signal, but it is not a promise: a turn
 * that fails to announce itself, a proxy that drops the socket, or a second tab
 * marking a point known all leave the rings stale. So a visible surface also
 * re-reads the topic on its own timer and swaps the map only when a score, a
 * status or a module count actually changed — mergeLiveMap hands back the
 * previous object when they did not, so an idle poll re-renders nothing.
 *
 * Used by both places that show scores: the outline on a topic page and the
 * rail beside a session.
 */
export function useLiveMasteryMap({
  pathId,
  apply,
}: {
  /** The topic being watched. An empty id disables the poll. */
  pathId: string | null | undefined;
  /** Merge a fresh topic into whatever this surface already holds. */
  apply: (merge: (previous: MasteryTopic | null) => MasteryTopic | null) => void;
}) {
  useEffect(() => {
    if (!pathId) return;
    let cancelled = false;
    let inFlight = false;

    const poll = async () => {
      if (cancelled || inFlight) return;
      if (typeof document !== "undefined" && document.visibilityState === "hidden") return;
      inFlight = true;
      try {
        const next = await fetchMasteryTopic(pathId, { cache: "no-store" });
        if (cancelled) return;
        apply((previous) => {
          if (!previous) return next;
          const map = mergeLiveMap(previous.map, next.map);
          if (map === previous.map) return previous;
          return map ? { ...previous, map, path_revision: next.path_revision } : previous;
        });
      } catch {
        // A quiet poll that fails changes nothing. The next one retries, and a
        // real error still surfaces through the full load.
      } finally {
        inFlight = false;
      }
    };

    const timer = window.setInterval(poll, LIVE_MAP_POLL_MS);
    return () => {
      cancelled = true;
      window.clearInterval(timer);
    };
  }, [apply, pathId]);
}
