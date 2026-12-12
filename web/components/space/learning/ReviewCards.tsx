"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { notify } from "@/lib/notifications";
import {
  answerReviewCard,
  cancelReviewPreparation,
  checkReviewDatesNow,
  clearReviewCard,
  fetchReviewCardPile,
  popReviewCard,
  putBackReviewCard,
  releasePoppedReviewCard,
  type PinnedReviewCard,
  type ReviewCardAnswerResult,
  type ReviewCardPile,
} from "@/lib/review-cards-api";

const HOUR_MS = 60 * 60 * 1000;
const POLL_MS = 60 * 1000;

type UseReviewCards = {
  pathId: string;
  sessionId: string | null;
  busy: boolean;
};

type Popup = { count: number; oldestDueAt: number | null };

export function dateLabel(timestamp: number): string {
  return new Date(timestamp * 1000).toLocaleDateString(undefined, {
    month: "short",
    day: "numeric",
  });
}

export function useReviewCards({ pathId, sessionId, busy }: UseReviewCards) {
  const [pile, setPile] = useState<ReviewCardPile | null>(null);
  const [pinned, setPinned] = useState<PinnedReviewCard | null>(null);
  const [popup, setPopup] = useState<Popup | null>(null);
  const [answerBusy, setAnswerBusy] = useState(false);
  const [error, setError] = useState("");
  const [grade, setGrade] = useState<ReviewCardAnswerResult | null>(null);
  const pinnedRef = useRef<PinnedReviewCard | null>(null);
  const sessionRef = useRef<string | null>(null);
  const gradeTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  useEffect(() => {
    pinnedRef.current = pinned;
  }, [pinned]);
  useEffect(() => {
    sessionRef.current = sessionId;
  }, [sessionId]);

  const popupKey = `${pathId}:${sessionId ?? ""}`;
  const refresh = useCallback(
    async (releasePopped = false) => {
      if (!sessionId) return;
      try {
        const data = await fetchReviewCardPile(pathId, sessionId, releasePopped);
        setPile(data);
        setPinned(data.pinned);
      } catch {
        // A quiet count must never interrupt the lesson.
      }
    },
    [pathId, sessionId]
  );

  useEffect(() => {
    if (!sessionId) return;
    void refresh(true); // A reload puts any old pinned card back.
  }, [pathId, refresh, sessionId]);

  useEffect(() => {
    if (!sessionId) return;
    const timer = window.setInterval(() => {
      if (!busy) void refresh(false);
    }, POLL_MS);
    return () => window.clearInterval(timer);
  }, [busy, pathId, refresh, sessionId]);

  useEffect(() => {
    if (!pile || pile.count <= 5 || busy || pinned || !sessionId) {
      setPopup(null);
      return;
    }
    try {
      const stored = Number(sessionStorage.getItem(`dt.review.popup.${popupKey}`) || "0");
      if (Date.now() - stored < HOUR_MS) return;
      sessionStorage.setItem(`dt.review.popup.${popupKey}`, String(Date.now()));
      setPopup({ count: pile.count, oldestDueAt: pile.oldest_due_at });
      const timer = window.setTimeout(() => setPopup(null), 8000);
      return () => window.clearTimeout(timer);
    } catch {
      // Blocked storage means no popup. The button stays available.
    }
  }, [busy, pathId, pile, pinned, popupKey, sessionId]);

  useEffect(
    () => () => {
      const activeSession = sessionRef.current;
      const activePinned = pinnedRef.current;
      if (gradeTimerRef.current) clearTimeout(gradeTimerRef.current);
      if (activeSession && activePinned) {
        void releasePoppedReviewCard(pathId, activeSession, true).catch(() => undefined);
      }
    },
    [pathId]
  );

  const closePopup = useCallback(
    (mute: boolean) => {
      setPopup(null);
      if (mute) {
        try {
          sessionStorage.setItem(
            `dt.review.popup.${popupKey}`,
            String(Date.now() + 1000 * HOUR_MS)
          );
        } catch {
          // Muting for this session is best-effort when storage is blocked.
        }
      }
    },
    [popupKey]
  );

  const popCard = useCallback(
    async (cardId: string) => {
      if (!sessionId || busy) {
        notify("Wait for the current lesson to finish.", { tone: "error" });
        return;
      }
      try {
        const card = await popReviewCard(pathId, cardId, sessionId);
        setPinned(card);
        setGrade(null);
        setError("");
        await refresh(false);
      } catch (reason) {
        notify(reason instanceof Error ? reason.message : "The card could not be pinned.", {
          tone: "error",
        });
      }
    },
    [busy, pathId, refresh, sessionId]
  );

  const putBack = useCallback(async () => {
    if (!sessionId || !pinned) return;
    try {
      await putBackReviewCard(pathId, pinned.card_id, sessionId);
    } catch {
      // The local card still closes; the next read restores the server truth.
    }
    setPinned(null);
    setGrade(null);
    setError("");
    await refresh(false);
  }, [pathId, pinned, refresh, sessionId]);

  const answerPinned = useCallback(
    async (content: string, options?: { holdGrade?: boolean }): Promise<boolean> => {
      if (!pinned || !sessionId || busy || answerBusy) return false;
      setAnswerBusy(true);
      setError("");
      setGrade(null);
      try {
        const result = await answerReviewCard(pathId, sessionId, content);
        if (result.status === "graded") {
          setGrade(result);
          if (gradeTimerRef.current) clearTimeout(gradeTimerRef.current);
          // The study screen's pinned bar clears itself after a moment because
          // it sits above a composer. The Review tab holds the verdict until
          // the learner presses "Next card" — the card is all that view shows.
          if (!options?.holdGrade) {
            gradeTimerRef.current = setTimeout(() => {
              setPinned(null);
              setGrade(null);
              void refresh(false);
            }, 1600);
          }
        } else {
          setError("Not graded. No grade was saved.");
        }
        return true; // The answer is complete. Never send it to the chat transcript.
      } catch {
        setError("Not graded. No grade was saved.");
        return true;
      } finally {
        setAnswerBusy(false);
      }
    },
    [answerBusy, busy, pathId, pinned, refresh, sessionId]
  );

  const cancelPreparation = useCallback(async () => {
    try {
      await cancelReviewPreparation(pathId);
      await refresh(false);
    } catch {
      notify("Card preparation could not be stopped.", { tone: "error" });
    }
  }, [pathId, refresh]);

  const checkNow = useCallback(async () => {
    try {
      await checkReviewDatesNow(pathId);
      await refresh(false);
    } catch (reason) {
      notify(reason instanceof Error ? reason.message : "The date check did not run.", {
        tone: "error",
      });
    }
  }, [pathId, refresh]);

  const clearCard = useCallback(
    async (cardId: string) => {
      try {
        await clearReviewCard(pathId, cardId);
        await refresh(false);
      } catch {
        notify("The card could not be cleared.", { tone: "error" });
      }
    },
    [pathId, refresh]
  );

  const clearPile = useCallback(async () => {
    if (!pile?.cards.length) return;
    try {
      await Promise.all(pile.cards.map((card) => clearReviewCard(pathId, card.card_id)));
      await refresh(false);
    } catch {
      notify("The list could not be cleared.", { tone: "error" });
    }
  }, [pathId, pile, refresh]);

  return {
    pile,
    pinned,
    popup,
    answerBusy,
    error,
    grade,
    closePopup,
    popCard,
    putBack,
    answerPinned,
    cancelPreparation,
    checkNow,
    clearCard,
    clearPile,
  };
}

export function PinnedReviewCardView({
  pinned,
  grade,
  error,
  busy,
  onPutBack,
}: {
  pinned: PinnedReviewCard;
  grade: ReviewCardAnswerResult | null;
  error: string;
  busy: boolean;
  onPutBack: () => void;
}) {
  const saved = grade?.status === "graded";
  return (
    <section className="mx-auto w-full max-w-[900px] px-4 pb-2 sm:px-7">
      <div className="rounded-xl border border-[var(--primary)]/30 bg-[var(--primary)]/[0.05] px-4 py-3">
        <div className="flex items-start justify-between gap-3">
          <div>
            <p className="text-[11px] uppercase tracking-wide text-[var(--muted-foreground)]">
              Answer this card
            </p>
            <p className="mt-1 text-[12px] text-[var(--muted-foreground)]">
              {pinned.objective_text} · {pinned.difficulty}
            </p>
          </div>
          <button
            type="button"
            onClick={onPutBack}
            disabled={busy}
            className="rounded-md border border-[var(--border)] px-2.5 py-1 text-[11px] text-[var(--muted-foreground)] disabled:opacity-50"
          >
            Put back
          </button>
        </div>
        <p className="mt-3 text-[14px] leading-6 text-[var(--foreground)]">
          {pinned.question_text}
        </p>
        {pinned.options.length ? (
          <ol className="mt-2 space-y-1 text-[12px] text-[var(--muted-foreground)]">
            {pinned.options.map((option, index) => (
              <li key={`${index}:${option}`}>
                {String.fromCharCode(65 + index)}. {option}
              </li>
            ))}
          </ol>
        ) : null}
        {pinned.source_refs.length ? (
          <p className="mt-2 text-[11px] text-[var(--muted-foreground)]">
            Source:{" "}
            {String(
              pinned.source_refs[0]?.title ?? pinned.source_refs[0]?.label ?? "Attached source"
            )}
          </p>
        ) : null}
        {busy ? (
          <p className="mt-3 text-[12px] text-[var(--muted-foreground)]">Checking your answer…</p>
        ) : null}
        {error ? <p className="mt-3 text-[12px] text-[var(--destructive)]">{error}</p> : null}
        {saved ? (
          <div className="mt-3 space-y-1 text-[12px] leading-5 text-[var(--foreground)]">
            <p>
              {grade?.receipt?.result === "correct" ? "Correct." : "Not correct."}{" "}
              {grade?.receipt?.feedback || ""}
            </p>
            <p>Answer: {grade?.expected_answer}</p>
            {grade?.explanation ? <p>{grade.explanation}</p> : null}
          </div>
        ) : null}
      </div>
    </section>
  );
}

export function ReviewCardsPopup({
  popup,
  onOpen,
  onMute,
  offset = 20,
}: {
  popup: Popup;
  onOpen: () => void;
  onMute: () => void;
  /** Distance from the bottom of the viewport. The composer sits there, and
   *  the notice must clear it rather than cover the send button. */
  offset?: number;
}) {
  return (
    <div
      className="fixed right-5 z-50 max-w-[calc(100vw-2.5rem)] rounded-xl border border-[var(--border)] bg-[var(--background)] px-4 py-3 shadow-lg"
      style={{ bottom: offset }}
    >
      <p className="text-[13px] text-[var(--foreground)]">
        {popup.count} waiting
        {popup.oldestDueAt ? ` · oldest due ${dateLabel(popup.oldestDueAt)}` : ""}
      </p>
      <div className="mt-2 flex gap-3">
        <button
          type="button"
          onClick={onOpen}
          className="text-[12px] font-medium text-[var(--primary)]"
        >
          Open cards
        </button>
        <button
          type="button"
          onClick={onMute}
          className="text-[12px] text-[var(--muted-foreground)]"
        >
          Mute for this session
        </button>
      </div>
    </div>
  );
}
