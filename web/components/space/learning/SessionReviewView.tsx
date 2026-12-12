"use client";

import { memo, useEffect, useState } from "react";
import { Loader2 } from "lucide-react";
import { useTranslation } from "react-i18next";

import InlineMarkdown from "@/components/common/InlineMarkdown";
import { LearningText } from "@/components/common/LearningText";
import type {
  PinnedReviewCard,
  ReviewCardAnswerResult,
  ReviewCardPile,
} from "@/lib/review-cards-api";

import { dateLabel } from "./ReviewCards";

/**
 * The Review tab: the spaced-repetition pile for this path, as the mockup's
 * review view.
 *
 * The mockup's big card is answerable in place — pick an option or write, then
 * submit and read the verdict. The real pile works the same way, with one
 * difference the mockup's stored data did not have: a waiting card's question
 * is only handed over when it is pinned. So before a pin, the big card is the
 * up-next preview with its Start button; after a pin it becomes the mockup's
 * full answer cycle. The queue below keeps the drawer's Pop and Clear actions,
 * in the mockup's row layout.
 *
 * A graded answer stays on screen until the learner asks for the next card.
 * The study screen's pinned bar auto-dismisses after a moment because it sits
 * above a composer; here the card is the whole point of the view, so the
 * verdict and the expected answer stay to be read.
 */

/** The in-progress answer on the pinned card. Lifted to the study screen
 *  when controlled, so switching tabs (which unmounts this view) keeps
 *  the learner's draft and pick. */
export interface ReviewDraftState {
  mode: "pick" | "write";
  picked: number | null;
  written: string;
  showAnswer: boolean;
}

function diffTone(difficulty: string): string {
  const value = difficulty.trim().toLowerCase();
  if (value === "easy") return "tone-ok";
  if (value === "hard") return "tone-bad";
  return "tone-mid";
}

function diffLabel(difficulty: string): string {
  const value = difficulty.trim().toLowerCase();
  if (value === "easy") return "Easy";
  if (value === "hard") return "Hard";
  return "Medium";
}

function SessionReviewViewView({
  pile,
  pinned,
  grade,
  error,
  busy,
  disabled,
  pendingStudyQuestion = false,
  retentionPercent,
  onPop,
  onClear,
  onCheckNow,
  onClearPile,
  onCancelPreparation,
  onAnswer,
  onPutBack,
  draft: controlledDraft,
  onDraftChange,
}: {
  pile: ReviewCardPile | null;
  pinned: PinnedReviewCard | null;
  grade: ReviewCardAnswerResult | null;
  error: string;
  /** An answer is being graded. */
  busy: boolean;
  /** A lesson turn is live, or the session is still opening. */
  disabled: boolean;
  /** A study question in this conversation is still open. The backend will
   *  not pin a card until it is answered, skipped or graded, so the view says
   *  so instead of letting Start fail in a toast. */
  pendingStudyQuestion?: boolean;
  retentionPercent: number;
  onPop: (cardId: string) => void;
  onClear: (cardId: string) => void;
  onCheckNow: () => void;
  onClearPile: () => void;
  onCancelPreparation: () => void;
  onAnswer: (content: string) => void;
  onPutBack: () => void;
  /** Controlled draft state; omit to keep the view's own. */
  draft?: ReviewDraftState;
  onDraftChange?: React.Dispatch<React.SetStateAction<ReviewDraftState>>;
}) {
  const { t } = useTranslation();
  const [internalDraft, setInternalDraft] = useState<ReviewDraftState>({
    mode: "pick",
    picked: null,
    written: "",
    showAnswer: false,
  });
  const draft = controlledDraft ?? internalDraft;
  const setDraft = onDraftChange ?? setInternalDraft;
  const { mode, picked, written, showAnswer } = draft;
  const setMode = (next: ReviewDraftState["mode"]) =>
    setDraft((prev) => ({ ...prev, mode: next }));
  const setPicked = (next: number | null) =>
    setDraft((prev) => ({ ...prev, picked: next }));
  const setWritten = (next: string) =>
    setDraft((prev) => ({ ...prev, written: next }));
  const setShowAnswer = (
    next: React.SetStateAction<boolean>,
  ) =>
    setDraft((prev) => ({
      ...prev,
      showAnswer: typeof next === "function" ? next(prev.showAnswer) : next,
    }));

  // A new pinned card starts a fresh answer cycle. When the draft is
  // controlled, the parent owns this reset (it must not fire on the
  // remount a tab switch causes, or the learner's draft would vanish).
  useEffect(() => {
    if (controlledDraft) return;
    setInternalDraft({
      mode: pinned?.options.length ? "pick" : "write",
      picked: null,
      written: "",
      showAnswer: false,
    });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [pinned?.card_id, pinned?.options.length]);

  const cards = pile?.cards ?? [];
  const multipleChoice =
    cards.filter((card) => card.question_kind === "exact").length +
    (pinned?.options.length ? 1 : 0);
  const writtenCount =
    cards.filter((card) => card.question_kind === "open").length +
    (pinned && !pinned.options.length ? 1 : 0);
  const readyCount = pile?.count ?? 0;
  const graded = grade?.status === "graded";
  const correct =
    graded && (grade.receipt?.is_correct === true || grade.receipt?.result === "correct");
  const expected = grade?.expected_answer ?? "";
  const canSubmit =
    !disabled &&
    !busy &&
    !graded &&
    (mode === "pick" ? picked !== null : written.trim().length > 0);

  const submit = () => {
    if (!pinned || !canSubmit) return;
    if (mode === "pick" && picked !== null) {
      // The stored answer key is the option's own text, so the option body is
      // what the grader compares against.
      onAnswer(pinned.options[picked]);
    } else {
      onAnswer(written.trim());
    }
  };

  return (
    <section aria-label={t("Review")}>
      <div className="viewhead">
        <div className="kick">{t("Review")}</div>
        <h2>
          {pile === null
            ? t("Loading your review cards…")
            : readyCount > 0
              ? t("{{count}} cards are ready on this path", { count: readyCount })
              : t("No review cards are ready")}
        </h2>
        <p className="viewsub">
          {readyCount > 0
            ? t(
                "{{mc}} multiple choice and {{written}} written. Sorted by when recall is predicted to fall past your {{retention}}% target.",
                {
                  mc: multipleChoice,
                  written: writtenCount,
                  retention: retentionPercent,
                }
              )
            : t(
                "Cards appear here as objectives you have learned come due. Checking now looks again straight away."
              )}
          {pile && pile.preparing > 0
            ? ` ${t("{{count}} more are still being prepared.", {
                count: pile.preparing,
              })}`
            : ""}
        </p>
        <div className="mt-3 flex flex-wrap items-center gap-2">
          <button type="button" onClick={onCheckNow} className="btn-secondary">
            {t("Check now")}
          </button>
          <button type="button" onClick={onClearPile} disabled={!cards.length} className="btn-text">
            {t("Clear list")}
          </button>
          {pile && pile.preparing > 0 ? (
            <span className="inline-flex items-center gap-2 text-[12px] text-[var(--muted)]">
              <Loader2 size={13} className="animate-spin" aria-hidden="true" />
              {t("Preparing one card")}
              <button type="button" onClick={onCancelPreparation} className="btn-text">
                {t("Cancel")}
              </button>
            </span>
          ) : null}
        </div>
      </div>

      {error ? (
        <p className="qstate err" role="alert">
          {error}
        </p>
      ) : null}

      {pendingStudyQuestion && !pinned ? (
        <p className="qstate ungraded" role="status">
          {t(
            "Answer the open question in Study first. A review card can only be pinned once it is answered, skipped or graded."
          )}
        </p>
      ) : null}

      {pinned ? (
        <div className="rcard big" data-review>
          <div className="rhead">
            <span className={`chip ${diffTone(pinned.difficulty)}`}>
              {t(diffLabel(pinned.difficulty))}
            </span>
            <span className="rfrom">{pinned.objective_text}</span>
            <span className="rdue">{t("due {{date}}", { date: dateLabel(pinned.due_at) })}</span>
          </div>
          <p className="rq">
            <LearningText size={18}>
              <InlineMarkdown content={pinned.question_text} />
            </LearningText>
          </p>

          {pinned.options.length ? (
            <div className="qmodehead">
              <button
                type="button"
                className={`qmode${mode === "pick" ? " active" : ""}`}
                onClick={() => setMode("pick")}
                disabled={graded}
              >
                {t("Pick an option")}
              </button>
              <button
                type="button"
                className={`qmode${mode === "write" ? " active" : ""}`}
                onClick={() => setMode("write")}
                disabled={graded}
              >
                {t("Answer in my own words")}
              </button>
              <span className="qmodenote">
                {t("A review card is self-checked, so it never moves mastery.")}
              </span>
            </div>
          ) : null}

          {pinned.options.length && mode === "pick" ? (
            <div className="ropts">
              {pinned.options.map((option, index) => {
                const isRight = graded && option === expected;
                const isWrongPick = graded && picked === index && !isRight;
                return (
                  <button
                    key={`${index}:${option}`}
                    type="button"
                    className={`ropt${picked === index ? " picked" : ""}${
                      isRight ? " right" : ""
                    }${isWrongPick ? " wrong" : ""}`}
                    onClick={() => setPicked(index)}
                    disabled={graded || busy}
                    aria-pressed={picked === index}
                  >
                    <span className="letter">{String.fromCharCode(65 + index)}</span>
                    <span className="obody">{option}</span>
                  </button>
                );
              })}
            </div>
          ) : (
            <div className="rwritten">
              <textarea
                rows={3}
                value={written}
                onChange={(event) => setWritten(event.target.value)}
                placeholder={t("Answer in your own words…")}
                disabled={graded || busy}
                aria-label={t("Answer in your own words")}
              />
            </div>
          )}

          <div className="qfootbar">
            <span className="qhint">
              {graded
                ? t("Read the verdict, then take the next card.")
                : mode === "pick" && pinned.options.length
                  ? t("Pick the option that answers the question.")
                  : t("Write your answer, then submit it for checking.")}
            </span>
            {graded ? (
              <button type="button" onClick={onPutBack} className="btn-primary">
                {t("Next card")}
              </button>
            ) : (
              <>
                <button
                  type="button"
                  onClick={onPutBack}
                  disabled={busy}
                  className="btn-text qskip"
                >
                  {t("Not now, keep it due")}
                </button>
                <button
                  type="button"
                  onClick={submit}
                  disabled={!canSubmit}
                  className="btn-primary rsubmit"
                >
                  {busy ? t("Checking…") : t("Submit")}
                </button>
              </>
            )}
          </div>

          {busy ? (
            <div className="qstate sending" role="status">
              <span className="spin" aria-hidden="true" /> {t("Checking your answer…")}
            </div>
          ) : null}

          {graded ? (
            <>
              <div className={`qstate ${correct ? "ok" : "err"}`} role="status">
                <strong>{correct ? t("Correct.") : t("Not correct.")}</strong>{" "}
                {grade.receipt?.feedback || ""}
              </div>
              <div className="qfactions">
                <button
                  type="button"
                  className="btn-text rreveal"
                  onClick={() => setShowAnswer((open) => !open)}
                  aria-expanded={showAnswer}
                >
                  {t("Show answer")}
                </button>
              </div>
              {showAnswer ? (
                <div className="ranswer">
                  <div className="rlabel">{t("Expected answer")}</div>
                  <p>{expected}</p>
                  {grade.explanation ? (
                    <>
                      <div className="rlabel">{t("Why")}</div>
                      <p>{grade.explanation}</p>
                    </>
                  ) : null}
                </div>
              ) : null}
            </>
          ) : null}
        </div>
      ) : cards.length ? (
        <div className="rcard big">
          <div className="rhead">
            <span className={`chip ${diffTone(cards[0].difficulty)}`}>
              {t(diffLabel(cards[0].difficulty))}
            </span>
            <span className="rfrom">{cards[0].objective_text}</span>
            <span className="rdue">{t("due {{date}}", { date: dateLabel(cards[0].due_at) })}</span>
          </div>
          <p className="rq">{t("Up next on this path")}</p>
          <p className="m-0 mb-4 text-[13.5px] leading-relaxed text-[var(--muted)]">
            {cards[0].question_kind === "exact"
              ? t(
                  "This card asks one multiple-choice question. Starting it opens the question here, pinned until you answer it or put it back."
                )
              : t(
                  "This card asks for a written answer. Starting it opens the question here, pinned until you answer it or put it back."
                )}
          </p>
          <div className="qfootbar">
            <span className="qhint">
              {t("{{kind}} · due {{date}}", {
                kind:
                  cards[0].question_kind === "exact" ? t("Multiple choice") : t("Written answer"),
                date: dateLabel(cards[0].due_at),
              })}
            </span>
            <button
              type="button"
              onClick={() => onClear(cards[0].card_id)}
              className="btn-text qskip"
            >
              {t("Clear")}
            </button>
            <button
              type="button"
              onClick={() => onPop(cards[0].card_id)}
              disabled={disabled || pendingStudyQuestion}
              className="btn-primary"
            >
              {t("Start this card")}
            </button>
          </div>
        </div>
      ) : pile ? (
        <div className="rcard big">
          <p className="rq">{t("Nothing is due right now")}</p>
          <p className="m-0 text-[13.5px] leading-relaxed text-[var(--muted)]">
            {t(
              "When a learned objective comes due, its card is prepared here and pinned in due order."
            )}
          </p>
        </div>
      ) : null}

      {cards.length > 1 ? (
        <>
          <div className="rlisthead">{t("Next in the queue")}</div>
          <div className="rlist">
            {cards.slice(1).map((card) => (
              <div className="rrow" key={card.card_id}>
                <span className={`chip ${diffTone(card.difficulty)}`}>
                  {t(diffLabel(card.difficulty))}
                </span>
                <span className="rrowq">{card.objective_text}</span>
                <span className="rrowdue">
                  {t("due {{date}}", { date: dateLabel(card.due_at) })}
                </span>
                <button
                  type="button"
                  onClick={() => onPop(card.card_id)}
                  disabled={disabled || pendingStudyQuestion || Boolean(pinned)}
                  className="btn-text"
                >
                  {t("Pop")}
                </button>
                <button type="button" onClick={() => onClear(card.card_id)} className="btn-text">
                  {t("Clear")}
                </button>
              </div>
            ))}
          </div>
        </>
      ) : null}

      <p className="viewfoot">
        {t(
          "Every card here is checked on its own. Answering one never moves mastery, and the lesson keeps its own place."
        )}
      </p>
    </section>
  );
}

/** Memoised: the parent re-renders on every streamed token and
 *  review poll, and this view's props only change when its own data does. */
export const SessionReviewView = memo(SessionReviewViewView);
