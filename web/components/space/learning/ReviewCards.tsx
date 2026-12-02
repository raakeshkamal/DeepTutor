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
const OVERDUE_MS = 7 * 24 * 60 * 60 * 1000;
const POLL_MS = 60 * 1000;

type UseReviewCards = {
  pathId: string;
  sessionId: string | null;
  busy: boolean;
};

type Popup = { count: number; oldestDueAt: number | null };

function dateLabel(timestamp: number): string {
  return new Date(timestamp * 1000).toLocaleDateString(undefined, {
    month: "short",
    day: "numeric",
  });
}

function timeAgo(timestamp: number | null): string {
  if (!timestamp) return "Not checked yet";
  const seconds = Math.max(0, Math.round((Date.now() - timestamp * 1000) / 1000));
  if (seconds < 60) return `Last checked ${seconds} seconds ago`;
  const minutes = Math.round(seconds / 60);
  return `Last checked ${minutes} minute${minutes === 1 ? "" : "s"} ago`;
}

function workerStale(pile: ReviewCardPile | null): boolean {
  return !pile?.last_run_at || Date.now() - pile.last_run_at * 1000 > 2 * 60 * 1000;
}

export function useReviewCards({ pathId, sessionId, busy }: UseReviewCards) {
  const [pile, setPile] = useState<ReviewCardPile | null>(null);
  const [drawerOpen, setDrawerOpen] = useState(false);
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
    [pathId, sessionId],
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
    if (!pile || pile.count <= 5 || busy || drawerOpen || pinned || !sessionId) {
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
  }, [busy, drawerOpen, pathId, pile, pinned, popupKey, sessionId]);

  useEffect(
    () => () => {
      const activeSession = sessionRef.current;
      const activePinned = pinnedRef.current;
      if (gradeTimerRef.current) clearTimeout(gradeTimerRef.current);
      if (activeSession && activePinned) {
        void releasePoppedReviewCard(pathId, activeSession, true).catch(() => undefined);
      }
    },
    [pathId],
  );

  const closePopup = useCallback((mute: boolean) => {
    setPopup(null);
    if (mute) {
      try {
        sessionStorage.setItem(
          `dt.review.popup.${popupKey}`,
          String(Date.now() + 1000 * HOUR_MS),
        );
      } catch {
        // Muting for this session is best-effort when storage is blocked.
      }
    }
  }, [popupKey]);

  const openDrawer = useCallback(() => {
    closePopup(true);
    setDrawerOpen(true);
  }, [closePopup]);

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
        setDrawerOpen(false);
        await refresh(false);
      } catch (reason) {
        notify(reason instanceof Error ? reason.message : "The card could not be pinned.", {
          tone: "error",
        });
      }
    },
    [busy, pathId, refresh, sessionId],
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
    async (content: string): Promise<boolean> => {
      if (!pinned || !sessionId || busy || answerBusy) return false;
      setAnswerBusy(true);
      setError("");
      setGrade(null);
      try {
        const result = await answerReviewCard(pathId, sessionId, content);
        if (result.status === "graded") {
          setGrade(result);
          if (gradeTimerRef.current) clearTimeout(gradeTimerRef.current);
          gradeTimerRef.current = setTimeout(() => {
            setPinned(null);
            setGrade(null);
            void refresh(false);
          }, 1600);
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
    [answerBusy, busy, pathId, pinned, refresh, sessionId],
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
    [pathId, refresh],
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

  const closeDrawer = useCallback(() => setDrawerOpen(false), []);

  return {
    pile,
    drawerOpen,
    pinned,
    popup,
    answerBusy,
    error,
    grade,
    openDrawer,
    closeDrawer,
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

export function ReviewCardsButton({
  pile,
  disabled,
  onClick,
}: {
  pile: ReviewCardPile | null;
  disabled: boolean;
  onClick: () => void;
}) {
  const count = pile?.count ?? 0;
  const oldest = pile?.oldest_due_at;
  return (
    <button
      type="button"
      onClick={onClick}
      disabled={disabled}
      title={oldest ? `Oldest due ${dateLabel(oldest)}` : "Review cards"}
      className="flex h-8 shrink-0 items-center gap-1.5 rounded-lg px-2 text-[12px] text-[var(--muted-foreground)] transition hover:bg-[var(--muted)]/60 hover:text-[var(--foreground)] disabled:opacity-60"
      aria-label="Review cards"
    >
      <span className="tabular-nums">{count} waiting</span>
      {oldest ? (
        <span className="hidden text-[11px] text-[var(--muted-foreground)] sm:inline">
          · {dateLabel(oldest)}
        </span>
      ) : null}
    </button>
  );
}

export function ReviewCardsDrawer({
  pile,
  disabled,
  onClose,
  onPop,
  onClear,
  onCheckNow,
  onClearPile,
  onCancelPreparation,
}: {
  pile: ReviewCardPile | null;
  disabled: boolean;
  onClose: () => void;
  onPop: (cardId: string) => void;
  onClear: (cardId: string) => void;
  onCheckNow: () => void;
  onClearPile: () => void;
  onCancelPreparation: () => void;
}) {
  const stale = workerStale(pile);
  return (
    <aside className="fixed right-0 top-0 z-40 h-full w-full max-w-[380px] border-l border-[var(--border)] bg-[var(--background)] shadow-xl">
      <div className="flex items-start justify-between gap-3 border-b border-[var(--border)] px-5 py-4">
        <div>
          <h2 className="text-[15px] font-semibold text-[var(--foreground)]">Review cards</h2>
          <div className="mt-1 flex items-center gap-2 text-[11px] text-[var(--muted-foreground)]">
            <span
              aria-hidden="true"
              className={`h-[7px] w-[7px] rounded-full ${stale ? "bg-[var(--destructive)]" : "bg-[var(--primary)]"}`}
            />
            {timeAgo(pile?.last_run_at ?? null)}
          </div>
        </div>
        <button
          type="button"
          onClick={onClose}
          className="rounded-md px-2 py-1 text-[12px] text-[var(--muted-foreground)] hover:bg-[var(--muted)]/60"
        >
          Close
        </button>
      </div>
      <div className="flex gap-2 px-5 py-3">
        <button
          type="button"
          onClick={onCheckNow}
          className="rounded-md border border-[var(--border)] px-3 py-1.5 text-[12px] text-[var(--foreground)] hover:bg-[var(--muted)]/50"
        >
          Check now
        </button>
        <button
          type="button"
          onClick={onClearPile}
          disabled={!pile?.cards.length}
          className="rounded-md border border-[var(--border)] px-3 py-1.5 text-[12px] text-[var(--muted-foreground)] disabled:opacity-50"
        >
          Clear list
        </button>
      </div>
      <div className="space-y-2 overflow-y-auto px-5 pb-6" style={{ maxHeight: "calc(100% - 130px)" }}>
        {pile?.preparing ? (
          <div className="flex items-center justify-between gap-3 rounded-xl border border-[var(--border)] px-3 py-2 text-[12px] text-[var(--muted-foreground)]">
            <span className="flex items-center gap-2">
              <span className="h-3 w-3 animate-spin rounded-full border-2 border-[var(--muted-foreground)] border-t-transparent" />
              Preparing one card
            </span>
            <button type="button" onClick={onCancelPreparation}>Cancel</button>
          </div>
        ) : null}
        {!pile?.cards.length ? (
          <p className="pt-8 text-center text-[13px] text-[var(--muted-foreground)]">
            No cards waiting.
          </p>
        ) : (
          pile.cards.map((card) => {
            const overdue = card.due_at * 1000 + OVERDUE_MS < Date.now();
            return (
              <div
                key={card.card_id}
                className="rounded-xl border border-[var(--border)] px-3 py-3"
              >
                <p className="text-[13px] font-medium leading-5 text-[var(--foreground)]">
                  {card.objective_text}
                </p>
                <p className="mt-1 text-[11px] text-[var(--muted-foreground)]">
                  {card.question_kind} · {card.difficulty} · due {dateLabel(card.due_at)}
                  {overdue ? " · overdue" : ""}
                </p>
                <div className="mt-3 flex gap-2">
                  <button
                    type="button"
                    onClick={() => onPop(card.card_id)}
                    disabled={disabled}
                    className="rounded-md bg-[var(--primary)] px-3 py-1.5 text-[12px] font-medium text-[var(--primary-foreground)] disabled:opacity-50"
                  >
                    Pop
                  </button>
                  <button
                    type="button"
                    onClick={() => onClear(card.card_id)}
                    className="rounded-md border border-[var(--border)] px-3 py-1.5 text-[12px] text-[var(--muted-foreground)]"
                  >
                    Clear
                  </button>
                </div>
              </div>
            );
          })
        )}
      </div>
    </aside>
  );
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
            Source: {String(pinned.source_refs[0]?.title ?? pinned.source_refs[0]?.label ?? "Attached source")}
          </p>
        ) : null}
        {busy ? (
          <p className="mt-3 text-[12px] text-[var(--muted-foreground)]">Checking your answer…</p>
        ) : null}
        {error ? (
          <p className="mt-3 text-[12px] text-[var(--destructive)]">{error}</p>
        ) : null}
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
