"use client";

/**
 * The study screen's composer: a lightweight, mastery-only reply box.
 *
 * This screen used to mount the full shared chat composer behind CSS that
 * hid its extra rows. Hiding is not removing: the shared composer still
 * downloaded the knowledge base list and initialized model, resource, and
 * reference pickers the redesign never shows. This composer owns only the
 * reply box, the context-window budget chip, and the send/stop button.
 * Files still attach by paste and drop onto the box.
 *
 * Everything the shared composer did at send time is preserved: the
 * pinned mastery capability is still asserted before the first turn, a
 * turn paused on an ask-user card still takes the reply as its answer,
 * a pinned review card still receives the text instead of a chat turn,
 * and sending stays blocked while the tutor is working.
 */

import { memo, useCallback, useEffect, useRef, useState } from "react";
import { ArrowUp, Square, X } from "lucide-react";
import { useTranslation } from "react-i18next";

import {
  COMMAND_CONFIRMATION_FAILED,
} from "@/features/chat/transport/command-delivery";
import { useChatStateAdapter } from "@/features/chat/ChatStateAdapter";
import {
  fileToPendingAttachment,
  selectAttachmentFiles,
  toOutgoingAttachment,
  type PendingAttachment,
} from "@/features/chat/controllers/pending-attachments";
import { MASTERY_CAPABILITY_VALUE } from "@/features/capabilities/presentation";
import { useAttachmentLimits } from "@/lib/attachment-limits";
import {
  hasPendingAskUser,
  REPLY_SENT_AS_NEW_MESSAGE,
} from "@/lib/ask-user-state";
import { notify } from "@/lib/notifications";
import { useWorkspaceChatActions } from "@/hooks/useWorkspaceChatActions";
import ContextBudgetChip from "@/components/chat/home/ContextBudgetChip";
import { useContextBudget } from "@/hooks/useContextBudget";

function MasteryComposerView({
  placeholder,
  disabled,
  prefillInputRef,
  pinnedCard = false,
  onReviewAnswer,
  reviewAnswerBusy = false,
}: {
  placeholder: string;
  /** The session is still opening — nothing can be sent yet. */
  disabled?: boolean;
  /** Lets the screen drop a handed-off opening line into the textarea. */
  prefillInputRef?: React.MutableRefObject<((text: string) => void) | null>;
  /** A review card is pinned. The composer accepts that answer only. */
  pinnedCard?: boolean;
  onReviewAnswer?: (content: string) => Promise<boolean> | boolean;
  reviewAnswerBusy?: boolean;
}) {
  const { state, sendMessage, submitUserReply, cancelStreamingTurn } =
    useChatStateAdapter();
  // The screen itself is the tutor loop: pin the capability so a resumed
  // session that stored another action still sends on the mastery loop.
  useWorkspaceChatActions({ pinnedCapability: MASTERY_CAPABILITY_VALUE });
  const { t } = useTranslation();

  const textareaRef = useRef<HTMLTextAreaElement | null>(null);
  const dragCounterRef = useRef(0);
  const attachmentErrorTimer = useRef<ReturnType<typeof setTimeout> | null>(
    null,
  );

  const [text, setText] = useState("");
  const [attachments, setAttachments] = useState<PendingAttachment[]>([]);
  const [attachmentError, setAttachmentError] = useState<string | null>(null);
  const [dragging, setDragging] = useState(false);
  const attachmentLimits = useAttachmentLimits();

  // A turn paused on an ask_user card is still "streaming", but typing an
  // answer is exactly how it moves forward — the composer stays live.
  //
  // A question card is NOT that: posing one ends the turn, so what the learner
  // types next is a new message — an answer they would rather write out, or a
  // question about the material. Routing it as a same-turn reply sent it into
  // a turn that was already over, and every message after a question came back
  // "this question is no longer active" until they reloaded.
  const awaitingUserReply = hasPendingAskUser(
    state.messages[state.messages.length - 1]?.events,
  );
  const streamingBlocked = Boolean(state.isStreaming && !awaitingUserReply);
  const canSend =
    !disabled &&
    !reviewAnswerBusy &&
    !streamingBlocked &&
    (text.trim().length > 0 || attachments.length > 0);

  const refill = useCallback(
    (value: string) => {
      setText(value);
      requestAnimationFrame(() => {
        const el = textareaRef.current;
        if (!el) return;
        el.focus();
        el.setSelectionRange(value.length, value.length);
      });
    },
    [],
  );

  // The screen hands an opening line into this box through the ref.
  useEffect(() => {
    if (!prefillInputRef) return;
    prefillInputRef.current = refill;
    return () => {
      prefillInputRef.current = null;
    };
  }, [prefillInputRef, refill]);

  // Land focus in the reply box on arrival, as the shared composer did.
  useEffect(() => {
    if (!disabled) textareaRef.current?.focus({ preventScroll: true });
    // Mount only: later disabled flips (session loading) must not steal focus.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // Grow with the text, capped where the mockup caps it.
  useEffect(() => {
    const el = textareaRef.current;
    if (!el) return;
    el.style.height = "auto";
    el.style.height = `${Math.min(el.scrollHeight, 132)}px`;
  }, [text]);

  useEffect(
    () => () => {
      if (attachmentErrorTimer.current) {
        clearTimeout(attachmentErrorTimer.current);
      }
    },
    [],
  );

  const showAttachmentError = useCallback((message: string) => {
    setAttachmentError(message);
    if (attachmentErrorTimer.current) {
      clearTimeout(attachmentErrorTimer.current);
    }
    attachmentErrorTimer.current = setTimeout(() => {
      setAttachmentError(null);
      attachmentErrorTimer.current = null;
    }, 4000);
  }, []);

  const filterAndReportFiles = useCallback(
    (files: File[]): File[] => {
      const { accepted, rejected } = selectAttachmentFiles(
        files,
        attachments.reduce((total, item) => total + (item.size ?? 0), 0),
        attachmentLimits,
      );
      if (rejected.length) {
        const first = rejected[0];
        let msg: string;
        if (first.reason === "too_large") {
          msg = t("File too large: {{name}}", { name: first.name });
        } else if (first.reason === "quota") {
          msg = t("Too many files, skipped some");
        } else {
          msg = t("Unsupported file type: {{name}}", { name: first.name });
        }
        showAttachmentError(msg);
      }
      return accepted;
    },
    [attachments, attachmentLimits, showAttachmentError, t],
  );

  const handleAddFiles = useCallback(
    async (files: File[]) => {
      const accepted = filterAndReportFiles(files);
      if (!accepted.length) return;
      const next = await Promise.all(accepted.map(fileToPendingAttachment));
      setAttachments((prev) => [...prev, ...next]);
    },
    [filterAndReportFiles],
  );

  const handlePaste = useCallback(
    async (event: React.ClipboardEvent) => {
      const items = Array.from(event.clipboardData.items);
      const files = items
        .filter((item) => item.kind === "file")
        .map((item) => item.getAsFile())
        .filter((f): f is File => f !== null);
      if (!files.length) return;
      const accepted = filterAndReportFiles(files);
      if (!accepted.length) return;
      event.preventDefault();
      const next = await Promise.all(accepted.map(fileToPendingAttachment));
      setAttachments((prev) => [...prev, ...next]);
    },
    [filterAndReportFiles],
  );

  const handleDragEnter = useCallback((event: React.DragEvent) => {
    event.preventDefault();
    event.stopPropagation();
    dragCounterRef.current += 1;
    if (event.dataTransfer.types.includes("Files")) setDragging(true);
  }, []);

  const handleDragLeave = useCallback((event: React.DragEvent) => {
    event.preventDefault();
    event.stopPropagation();
    dragCounterRef.current -= 1;
    if (dragCounterRef.current <= 0) setDragging(false);
  }, []);

  const handleDragOver = useCallback((event: React.DragEvent) => {
    event.preventDefault();
    event.stopPropagation();
  }, []);

  const handleDrop = useCallback(
    (event: React.DragEvent) => {
      event.preventDefault();
      event.stopPropagation();
      dragCounterRef.current = 0;
      setDragging(false);
      const files = Array.from(event.dataTransfer.files);
      if (files.length) void handleAddFiles(files);
    },
    [handleAddFiles],
  );

  const clearComposer = useCallback(() => {
    setText("");
    setAttachments([]);
  }, []);

  const handleSend = useCallback(() => {
    if (disabled || reviewAnswerBusy || streamingBlocked) return;
    const content = text.trim();
    if (!content && attachments.length === 0) return;
    const outgoing = attachments.map(toOutgoingAttachment);

    // A popped review card is not a chat turn. Its answer goes straight to
    // the independent assessor and never enters the message table. A
    // refusal puts the answer back in the box instead of losing it.
    if (pinnedCard && onReviewAnswer) {
      if (!content || reviewAnswerBusy) return;
      clearComposer();
      void Promise.resolve(onReviewAnswer(content))
        .then((handled) => {
          if (!handled) refill(content);
        })
        .catch(() => {
          notify("Not graded. No grade was saved.", { tone: "error" });
          refill(content);
        });
      return;
    }

    const sendAsNewMessage = () => sendMessage(content, outgoing);

    // A turn paused on a question: what the learner typed is their answer,
    // not a new message. See ChatWorkspace's handleSend for the same routing
    // — including the fall-through, which is the part that matters: the
    // composer has already cleared the box, so stopping on a refusal
    // discarded what they wrote.
    if (awaitingUserReply && content) {
      clearComposer();
      void submitUserReply({ text: content })
        .then((sent) => {
          if (sent) return;
          notify(t(REPLY_SENT_AS_NEW_MESSAGE));
          sendAsNewMessage();
        })
        .catch(() => {
          notify(t(COMMAND_CONFIRMATION_FAILED), { tone: "error" });
          refill(content);
        });
      return;
    }

    clearComposer();
    void sendAsNewMessage();
  }, [
    attachments,
    awaitingUserReply,
    clearComposer,
    disabled,
    onReviewAnswer,
    pinnedCard,
    refill,
    reviewAnswerBusy,
    sendMessage,
    streamingBlocked,
    submitUserReply,
    t,
    text,
  ]);

  const handleKeyDown = useCallback(
    (event: React.KeyboardEvent<HTMLTextAreaElement>) => {
      if (event.key !== "Enter" || event.shiftKey) return;
      if (event.nativeEvent.isComposing) return;
      event.preventDefault();
      handleSend();
    },
    [handleSend],
  );

  // The context chip: the measured context-window budget of the last
  // completed turn (ring + percent), exactly as the mockup ports it. A
  // live measurement wins; paged history previews carry none, so the
  // server-seeded budget from the session load is the fallback.
  const measuredBudget = useContextBudget(state.messages);
  const budget = measuredBudget ?? state.contextBudget;

  const sendState = streamingBlocked
    ? "streaming"
    : canSend
      ? "ready"
      : "idle";

  return (
    <div
      className={`mastery-composer composer${dragging ? " dragging" : ""}`}
      onDragEnter={handleDragEnter}
      onDragLeave={handleDragLeave}
      onDragOver={handleDragOver}
      onDrop={handleDrop}
    >
      {attachments.length > 0 ? (
        <div className="mc-attachments">
          {attachments.map((attachment, index) => (
            <span key={`${attachment.filename}-${index}`} className="mc-attachment">
              <span className="mc-attachment-name">{attachment.filename}</span>
              <button
                type="button"
                className="mc-attachment-remove"
                aria-label={t("Remove attachment")}
                onClick={() =>
                  setAttachments((prev) => prev.filter((_, i) => i !== index))
                }
              >
                <X aria-hidden className="size-3" />
              </button>
            </span>
          ))}
        </div>
      ) : null}
      {attachmentError ? (
        <div className="mc-attach-error" role="alert">
          {attachmentError}
        </div>
      ) : null}
      <div className="box">
        <textarea
          ref={textareaRef}
          className="reply"
          rows={1}
          value={text}
          placeholder={pinnedCard ? t("Answer this card…") : placeholder}
          aria-label={placeholder}
          disabled={disabled || reviewAnswerBusy}
          onChange={(event) => setText(event.target.value)}
          onKeyDown={handleKeyDown}
          onPaste={handlePaste}
        />
        <div className="reply-actions">
          {budget ? (
            <div className="budget">
              <ContextBudgetChip budget={budget} />
            </div>
          ) : null}
        {streamingBlocked ? (
          <button
            type="button"
            className="sendbtn reply-send"
            data-state="streaming"
            aria-label={t("Stop generating")}
            title={t("Stop generating")}
            onClick={() => void cancelStreamingTurn()}
          >
            <span className="send-spin" aria-hidden />
            <ArrowUp aria-hidden className="glyph-arrow size-4" />
            <Square aria-hidden className="glyph-square size-3" />
          </button>
        ) : (
          <button
            type="button"
            className="sendbtn reply-send"
            data-state={sendState}
            aria-label={pinnedCard ? t("Send answer") : t("Send")}
            title={pinnedCard ? t("Send answer") : t("Send")}
            disabled={!canSend}
            onClick={handleSend}
          >
            <ArrowUp aria-hidden className="glyph-arrow size-4" />
            <Square aria-hidden className="glyph-square size-3" />
          </button>
        )}
        </div>
      </div>
      <div className="hint">
        {t("Enter to send, Shift Enter for a new line")}
      </div>
    </div>
  );
}

/** Memoised: the parent re-renders on every streamed token and
 *  review poll, and this view's props only change when its own data does. */
export const MasteryComposer = memo(MasteryComposerView);
