"use client";

import { scopedUrl } from "@/lib/workspace-scope";
import { MASTERY_HOME, masterySessionsRoute } from "@/lib/learning-routes";

import { browserStorage } from "@/shared/storage";
import Tooltip from "@/shared/ui/Tooltip";

import dynamic from "next/dynamic";
import Link from "next/link";
import {
  ArrowLeft,
  ArrowRight,
  BookmarkPlus,
  Compass,
  Flag,
  Loader2,
  Map as MapIcon,
  MessageCircle,
  Sparkles,
} from "lucide-react";
import { useCallback, useDeferredValue, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { useTranslation } from "react-i18next";

import { ChatViewerBridges } from "@/components/chat/home/ChatViewerBridges";
import { buildSessionActivity } from "@/lib/session-activity";
import Image from "next/image";
import { TurnNavigator } from "@/components/chat/home/TurnNavigator";
import SessionViewerPanel, {
  type SessionViewerPanelHandle,
} from "@/components/chat/home/LazySessionViewerPanel";
import { type MessageAttachment, useChatStateAdapter } from "@/features/chat/ChatStateAdapter";
import { useChatAutoScroll } from "@/hooks/useChatAutoScroll";
import { useMasteryOpening } from "@/hooks/useMasteryOpening";
import { useMasteryStudySession } from "@/hooks/useMasteryStudySession";
import { useMeasuredHeight } from "@/hooks/useMeasuredHeight";
import { useStableToolResultEvents } from "@/hooks/useStableToolResultEvents";
import type { MasteryTopic } from "@/lib/learning-api";
import { copyText } from "@/lib/clipboard";
import { consumePendingPrompt } from "@/lib/pending-prompt";
import { buildChatOutline, scrollToChatTurn } from "@/lib/chat-outline";
import { masterySessionRoute, type MasteryMode } from "@/lib/mastery-mode";
import { workspaceActionNeedsConfiguration } from "@/lib/workspace-mode";

import { ActivityHeader } from "@/components/activity";

import { PinnedReviewCardView, ReviewCardsPopup, useReviewCards } from "./ReviewCards";
import { SessionTabs, type SessionView } from "./SessionTabs";
import { ThemeToggle } from "./ThemeToggle";
import { ObjectiveGateCard } from "./ObjectiveGateCard";
import { SessionSideStats } from "./SessionSideStats";
import { SessionOutlineView } from "./SessionOutlineView";
import { SessionReviewView, type ReviewDraftState } from "./SessionReviewView";
import { collectMasteryGrades } from "@/lib/mastery-question";
import { masteryObjectiveKeys } from "@/lib/mastery-objective-sections";
import { topicDisplayName, type Translate } from "./format";

import { ProgressRing } from "./ProgressRing";
import { PathTitle } from "./PathTitle";
import { StudyOutline } from "./StudyOutline";

const OUTLINE_STORAGE_KEY = "dt.mastery.outline";
const SIDE_STORAGE_KEY = "dt.mastery.sidecol";

/**
 * How each kind of session presents itself, and what it opens with.
 *
 * ``autoOpen`` is the message the screen sends on the learner's behalf. Only
 * the outline session has one, and it has one for a reason: arriving there is
 * not a choice the learner made from a menu — they pressed "design the outline
 * with the tutor" and were moved to a screen that, left alone, would sit empty
 * waiting for them to work out what to type. The work is already agreed; the
 * session should be doing it.
 */
const MODE_PRESENTATION: Record<
  MasteryMode,
  {
    /** One line under the header: what this mode is and is not. */
    noteKey: string;
    /** The empty conversation's heading and the line under it. */
    emptyTitleKey: string;
    emptyBodyKey: string;
  }
> = {
  outline: {
    noteKey: "Nothing is being taught yet — this mode agrees on what you will learn.",
    emptyTitleKey: "Design your outline",
    emptyBodyKey:
      "The tutor reads the materials you chose, asks what you already know, and proposes a route you can change.",
  },
  study: {
    noteKey: "",
    // Study's heading is the waypoint itself; these are only its body and
    // are never read for the title.
    emptyTitleKey: "",
    emptyBodyKey:
      "Your tutor adapts to your answers. Begin with a quick check, an intuitive explanation, or a challenge.",
  },
  review: {
    noteKey: "This mode re-tests what you have already learned. It will not teach anything new.",
    emptyTitleKey: "Go back over what you know",
    emptyBodyKey:
      "Review re-tests what you have already mastered. Due items come first, but you can revisit anything.",
  },
};

const MasteryComposer = dynamic(() =>
  import("./MasteryComposer").then((module) => module.MasteryComposer)
);
const LevelUpCelebration = dynamic(
  () => import("./LevelUpCelebration").then((module) => module.LevelUpCelebration),
  { ssr: false }
);

const ChatMessageList = dynamic(() =>
  import("@/features/chat/messages").then((module) => module.ChatMessageList)
);

/** Ways in, per mode. What "start" means is not the same in all three. */
const STARTERS: Record<MasteryMode, readonly { icon: typeof Compass; key: string }[]> = {
  outline: [
    { icon: Compass, key: "Draft an outline from the materials I chose" },
    { icon: Sparkles, key: "Ask me a few things first, then propose an outline" },
    { icon: Flag, key: "I want to talk about how far I need to get" },
  ],
  study: [
    { icon: Compass, key: "Start with a quick check of what I already know" },
    { icon: Sparkles, key: "Teach me from intuition and one concrete example" },
    { icon: Flag, key: "Give me a challenging question right away" },
  ],
  review: [
    { icon: Compass, key: "Review what is due today" },
    { icon: Sparkles, key: "Go back over what I found hardest" },
    { icon: Flag, key: "Test me on everything I have mastered" },
  ],
};

/**
 * Where the tutor is. The id matters as much as the name: the outline
 * highlights by id, so two knowledge points that happen to share a name
 * can no longer both light up.
 */
function currentWaypoint(topic: MasteryTopic, fallback: string, t: Translate) {
  if (topic.next.knowledge_point_name) {
    return {
      id: topic.next.knowledge_point_id,
      name: topic.next.knowledge_point_name,
    };
  }
  for (const region of topic.map.modules) {
    const point = region.knowledge_points.find((item) => item.status !== "mastered");
    if (point) return { id: point.id, name: point.name };
  }
  return {
    id: "",
    name: topic.map.complete ? t("All complete") : fallback,
  };
}

export function MasteryStudy({
  pathId,
  routeSessionId,
  requestedMode = "study",
}: {
  pathId: string;
  routeSessionId?: string;
  /** What a conversation opened here is for; ignored for an existing one. */
  requestedMode?: MasteryMode;
}) {
  const { t } = useTranslation();
  const {
    state,
    sendMessage,
    submitUserReply,
    resendLastMessage,
    deleteTurn,
    discardFailedSubmission,
    retryFailedSubmission,
    editMessage,
    switchBranch,
    loadMessageTrace,
    releaseMessageTrace,
    loadOlderMessages,
  } = useChatStateAdapter();
  const {
    topic,
    topicError,
    knowledgeBases,
    sessionError,
    sessionLoading,
    sessionMode,
    renameTopic,
  } = useMasteryStudySession(pathId, routeSessionId, requestedMode);
  const review = useReviewCards({
    pathId,
    sessionId: state.sessionId ?? null,
    busy: state.isStreaming || sessionLoading || Boolean(sessionError),
  });
  // The Review tab's in-progress answer lives here, not in the view, so
  // unmounting the view on a tab switch keeps the learner's draft. A new
  // pinned card starts a fresh answer cycle.
  const [reviewDraft, setReviewDraft] = useState<ReviewDraftState>({
    mode: "pick",
    picked: null,
    written: "",
    showAnswer: false,
  });
  useEffect(() => {
    setReviewDraft({
      mode: review.pinned?.options.length ? "pick" : "write",
      picked: null,
      written: "",
      showAnswer: false,
    });
  }, [review.pinned?.card_id, review.pinned?.options.length]);
  // The three views of this sitting. The hash carries the choice, as in the
  // mockup, so a link to #review lands on the pile rather than the transcript.
  const [view, setView] = useState<SessionView>(() => {
    if (typeof window === "undefined") return "study";
    const hash = window.location.hash.replace("#", "");
    return hash === "review" || hash === "outline" ? hash : "study";
  });
  const studyScrollTopRef = useRef(0);
  const reviewScrollTopRef = useRef(0);
  const outlineScrollTopRef = useRef(0);
  const reviewScrollRef = useRef<HTMLDivElement | null>(null);
  const outlineScrollRef = useRef<HTMLDivElement | null>(null);
  // Study mounts on first visit and stays mounted after that: rebuilding
  // the transcript DOM on every return cost seconds, while Review and
  // Outline are cheap enough to render only while selected. Its scroll
  // offset still restores from the ref below, because a display:none
  // replaced element does not reliably keep its scrollTop.
  const [studyVisited, setStudyVisited] = useState(view === "study");
  // Bumped on entering Study so the auto-scroll observers attach to the
  // container when it first mounts (a ref change alone is not reactive).
  const [studyMountKey, setStudyMountKey] = useState(0);
  const enterView = useCallback((next: SessionView) => {
    if (next === "study") {
      setStudyVisited(true);
      setStudyMountKey((key) => key + 1);
    }
    setView(next);
  }, []);
  const selectView = useCallback(
    (next: SessionView) => {
      enterView(next);
      window.history.replaceState(null, "", `#${next}`);
    },
    [enterView],
  );
  useEffect(() => {
    const onHash = () => {
      const hash = window.location.hash.replace("#", "");
      if (hash === "review" || hash === "outline" || hash === "study") {
        enterView(hash);
      }
    };
    window.addEventListener("hashchange", onHash);
    return () => window.removeEventListener("hashchange", onHash);
  }, [enterView]);

  const deferredMessages = useDeferredValue(state.messages);
  // Every objective section's card registers itself here so the scroll
  // handler can dock and fold each one as its own section passes (see the
  // onScroll handler on the transcript below).
  const gateCardsRef = useRef<Set<HTMLElement>>(new Set());
  const registerGateCard = useCallback((el: HTMLElement | null) => {
    if (!el) return;
    gateCardsRef.current.add(el);
    return () => {
      gateCardsRef.current.delete(el);
    };
  }, []);
  // Which knowledge point each message belongs to, read off its own events.
  // Keyed by message id rather than by the message object: every streamed
  // token replaces the live message object while its id stays the same, and
  // an object-keyed lookup missed the reply on the immediate render — the
  // reply jumped outside its section and back twice per token. Deferred with
  // the grades so a streamed token never pays for a full transcript scan.
  // ``undefined`` means "not in this delayed copy yet": the list keeps the
  // message in the section it is already in until the scan catches up.
  const objectiveKeys = useMemo(() => {
    const byId = new Map<number, string | null>();
    const byObject = new Map<object, string | null>();
    if (!topic) return { byId, byObject };
    const nameToId = new Map(
      topic.map.modules.flatMap((mod) =>
        mod.knowledge_points.map((kp) => [kp.name, kp.id] as const)
      )
    );
    const keys = masteryObjectiveKeys(deferredMessages, nameToId);
    deferredMessages.forEach((message, index) => {
      const key = keys[index] ?? null;
      if (message.id != null) byId.set(message.id, key);
      else byObject.set(message, key);
    });
    return { byId, byObject };
  }, [deferredMessages, topic]);
  const objectiveKeyForMessage = useCallback(
    (message: object & { id?: number }) => {
      if (message.id != null) return objectiveKeys.byId.get(message.id);
      return objectiveKeys.byObject.get(message);
    },
    [objectiveKeys]
  );
  const renderObjectiveCard = useCallback(
    (knowledgePointId: string) =>
      topic ? (
        <ObjectiveGateCard topic={topic} waypointId={knowledgePointId} cardRef={registerGateCard} />
      ) : null,
    [topic, registerGateCard]
  );
  // Verdicts change only when a tool_result arrives; plain streamed tokens
  // leave this list at the same identity, so SessionSideStats stays memoised.
  const verdictEvents = useStableToolResultEvents(deferredMessages);
  const sessionGrades = useMemo(
    () => [...collectMasteryGrades([{ events: verdictEvents }]).values()],
    [verdictEvents]
  );
  const hasMessages = state.messages.length > 0;
  const prefillInputRef = useRef<((text: string) => void) | null>(null);
  const viewerPanelRef = useRef<SessionViewerPanelHandle | null>(null);

  // Attachment cards were rendered without a click handler here, so a
  // generated file or image in the transcript simply did nothing when
  // clicked. The viewer panel below is already mounted; this opens the
  // attachment in it, the same way chat does.
  const handlePreviewMessageAttachment = useCallback((attachment: MessageAttachment) => {
    viewerPanelRef.current?.openFileTab(attachment);
  }, []);
  const [viewerOpen, setViewerOpen] = useState(false);
  // Memoised for the same reason as the grade scan: this walks every event
  // of a long transcript, and the parent re-renders on tab switches, toggles
  // and review polls that have nothing to do with activity.
  const sessionActivity = useMemo(() => buildSessionActivity(state.messages), [state.messages]);
  /* ── Transcript scrolling ────────────────────────────────────────────
     Was a bare `scrollIntoView` keyed on message count — no notion of the
     user having scrolled away, so it yanked the view back to the bottom
     on every delta regardless. See ReadingCompanion for the same wiring. */
  const { ref: composerBoxRef, height: composerHeight } = useMeasuredHeight<HTMLDivElement>();
  const lastMessage = state.messages[state.messages.length - 1];
  const {
    containerRef: messagesContainerRef,
    endRef: messagesEndRef,
    shouldAutoScrollRef,
    scrollToBottom,
    handleScroll: handleMessagesScroll,
  } = useChatAutoScroll({
    hasMessages,
    isStreaming: state.isStreaming,
    composerHeight,
    messageCount: state.messages.length,
    lastMessageContent: lastMessage?.content,
    lastEventCount: lastMessage?.events?.length,
    scrollKey: studyMountKey,
  });
  // Only the selected pane renders, so returning to a view remounts its
  // content. Restore each pane's scroll offset from its ref; Study only
  // when the reader had scrolled away from the live end (the auto-scroll
  // hook owns the pin otherwise).
  useLayoutEffect(() => {
    if (view === "study") {
      const container = messagesContainerRef.current;
      if (container && !shouldAutoScrollRef.current) {
        container.scrollTop = studyScrollTopRef.current;
      }
    } else if (view === "review") {
      if (reviewScrollRef.current) {
        reviewScrollRef.current.scrollTop = reviewScrollTopRef.current;
      }
    } else if (outlineScrollRef.current) {
      outlineScrollRef.current.scrollTop = outlineScrollTopRef.current;
    }
  }, [view, studyMountKey, messagesContainerRef, shouldAutoScrollRef]);
  const pendingPrependRef = useRef<{
    height: number;
    top: number;
    lastHeight: number;
    stableHits: number;
  } | null>(null);
  const handleLoadOlderMessages = useCallback(async () => {
    // One adjustment at a time: a second trigger mid-settle would
    // overwrite the baseline and double-count the delta.
    if (pendingPrependRef.current) return;
    const container = messagesContainerRef.current;
    pendingPrependRef.current = {
      height: container?.scrollHeight ?? 0,
      top: container?.scrollTop ?? 0,
      lastHeight: container?.scrollHeight ?? 0,
      stableHits: 0,
    };
    const added = await loadOlderMessages();
    if (!added) pendingPrependRef.current = null;
  }, [loadOlderMessages, messagesContainerRef]);
  // Keep the reader's place when an older page lands above them. The rows
  // render through a deferred value, so the adjustment retries until the
  // new content has actually grown the scroll height.
  const settlePrepend = useCallback(() => {
    const pending = pendingPrependRef.current;
    if (!pending) return;
    const container = messagesContainerRef.current;
    if (!container) return;
    const delta = container.scrollHeight - pending.height;
    if (delta <= 0) return;
    // The deferred rows land in chunks; only correct once the height has
    // held steady across checks, or the correction lands mid-growth and
    // the rest of the delta pushes the reader off their place.
    if (container.scrollHeight === pending.lastHeight) {
      pending.stableHits += 1;
    } else {
      pending.lastHeight = container.scrollHeight;
      pending.stableHits = 0;
      return;
    }
    if (pending.stableHits < 2) return;
    pendingPrependRef.current = null;
    container.scrollTop = pending.top + delta;
  }, [messagesContainerRef]);
  useLayoutEffect(() => {
    settlePrepend();
  }, [state.messages, settlePrepend]);
  useEffect(() => {
    if (!pendingPrependRef.current) return;
    // The deferred transcript may take a frame or two (or a long render)
    // to land; poll briefly until the height actually grows.
    let attempts = 0;
    const timer = setInterval(() => {
      settlePrepend();
      attempts += 1;
      if (!pendingPrependRef.current || attempts > 150) {
        clearInterval(timer);
        pendingPrependRef.current = null;
      }
    }, 100);
    return () => clearInterval(timer);
  }, [state.messages, settlePrepend]);
  const [pendingJumpKey, setPendingJumpKey] = useState<string | null>(null);
  useEffect(() => {
    if (!pendingJumpKey) return;
    const targetId = Number(pendingJumpKey);
    const present = state.messages.some((m) => m.id === targetId);
    if (present) {
      if (
        scrollToChatTurn(messagesContainerRef.current, pendingJumpKey, {
          topOffset: 56,
          flash: true,
        })
      ) {
        shouldAutoScrollRef.current = false;
      }
      setPendingJumpKey(null);
    } else if (state.hasOlderMessages && !state.loadingOlderMessages) {
      void handleLoadOlderMessages();
    } else if (!state.hasOlderMessages) {
      setPendingJumpKey(null);
    }
  }, [
    pendingJumpKey,
    state.messages,
    state.hasOlderMessages,
    state.loadingOlderMessages,
    handleLoadOlderMessages,
    messagesContainerRef,
    shouldAutoScrollRef,
  ]);
  const chatOutline = useMemo(
    () => buildChatOutline(state.messages, state.selectedBranches),
    [state.messages, state.selectedBranches]
  );
  // The study composer lists KB sources by label, but the stored request
  // snapshot keeps the qualified ref — resolve it so sent-message reference
  // chips read the same way.
  const kbDisplayNames = useMemo(
    () =>
      Object.fromEntries(
        (topic?.sources ?? [])
          .filter((source) => source.kind === "knowledge_base" && source.source_id && source.label)
          .map((source) => [source.source_id as string, source.label])
      ),
    [topic]
  );
  // ChatMessageList is memoised, and three inline props at its call site
  // defeated that memo on every render of this component: a fresh Set and two
  // fresh closures meant a 512-message transcript re-rendered whenever
  // anything here changed — a tab switch, the stats toggle, a review poll.
  // Stable props let the memo do its job; the transcript only re-renders
  // when the messages themselves change.
  const availableKbNames = useMemo(() => new Set(knowledgeBases), [knowledgeBases]);
  const handlePopCard = useCallback(
    (cardId: string) => {
      void review.popCard(cardId);
    },
    [review.popCard]
  );
  const handleClearCard = useCallback(
    (cardId: string) => {
      void review.clearCard(cardId);
    },
    [review.clearCard]
  );
  const handleCheckNow = useCallback(() => {
    void review.checkNow();
  }, [review.checkNow]);
  const handleClearPile = useCallback(() => {
    void review.clearPile();
  }, [review.clearPile]);
  const handleCancelPreparation = useCallback(() => {
    void review.cancelPreparation();
  }, [review.cancelPreparation]);
  const handleReviewAnswer = useCallback(
    (content: string) => {
      void review.answerPinned(content, { holdGrade: true });
    },
    [review.answerPinned]
  );
  const handlePutBack = useCallback(() => {
    void review.putBack();
  }, [review.putBack]);
  const handleLoadMessageTrace = useCallback(
    (messageId: number) =>
      state.sessionId ? loadMessageTrace(state.sessionId, messageId) : Promise.resolve(),
    [state.sessionId, loadMessageTrace]
  );
  const handleReleaseMessageTrace = useCallback(
    (messageId: number) => {
      if (state.sessionId) {
        releaseMessageTrace(state.sessionId, messageId);
      }
    },
    [state.sessionId, releaseMessageTrace]
  );
  const jumpToTurn = useCallback(
    (key: string) => {
      if (
        scrollToChatTurn(messagesContainerRef.current, key, {
          topOffset: 56,
          flash: true,
        })
      ) {
        shouldAutoScrollRef.current = false;
      } else {
        // The turn sits on an older, not-yet-loaded page. The effect above
        // pages older history in until it exists, then scrolls to it.
        setPendingJumpKey(key);
      }
    },
    [messagesContainerRef, shouldAutoScrollRef]
  );
  const resumeFollowingLatest = useCallback(() => {
    shouldAutoScrollRef.current = true;
    scrollToBottom("instant");
  }, [scrollToBottom, shouldAutoScrollRef]);

  // A new turn is the clearest possible "show me the answer" — re-arm the
  // pin even if a previous turn's browsing had released it.
  useEffect(() => {
    if (!state.isStreaming) return;
    shouldAutoScrollRef.current = true;
    const container = messagesContainerRef.current;
    if (container) container.scrollTop = container.scrollHeight;
  }, [messagesContainerRef, shouldAutoScrollRef, state.isStreaming]);
  const [pendingPrompt, setPendingPrompt] = useState<string | null>(null);
  // Reading a conversation and consulting the map are different moments, so
  // the rail is dismissible — and the choice sticks, since a learner who
  // wants the width wants it on every session, not just this one.
  const [outlineOpen, setOutlineOpen] = useState(true);
  useEffect(() => {
    try {
      // eslint-disable-next-line react-hooks/set-state-in-effect
      setOutlineOpen(browserStorage.readRaw("local", OUTLINE_STORAGE_KEY) !== "0");
    } catch {
      // Private mode / blocked storage: the default (open) stands.
    }
  }, []);
  const [sideOpen, setSideOpen] = useState(true);
  useEffect(() => {
    try {
      // eslint-disable-next-line react-hooks/set-state-in-effect
      setSideOpen(browserStorage.readRaw("local", SIDE_STORAGE_KEY) !== "0");
    } catch {
      // Private mode / blocked storage: the default (open) stands.
    }
  }, []);
  const toggleSide = useCallback(() => {
    setSideOpen((open) => {
      const next = !open;
      try {
        browserStorage.writeRaw("local", SIDE_STORAGE_KEY, next ? "1" : "0");
      } catch {
        // Preference is best-effort; the session still honours the toggle.
      }
      return next;
    });
  }, []);

  const toggleOutline = useCallback(() => {
    setOutlineOpen((open) => {
      const next = !open;
      try {
        browserStorage.writeRaw("local", OUTLINE_STORAGE_KEY, next ? "1" : "0");
      } catch {
        // Preference is best-effort; the session still honours the toggle.
      }
      return next;
    });
  }, []);

  // A Mastery hand-off may have written the opening line before sending
  // the learner here. Consumed once, so a refresh does not retype it — but
  // held until the composer exists: on the first render this screen is still
  // waiting on the topic and has nothing to type into.
  useEffect(() => {
    const pending = consumePendingPrompt("mastery_path");
    // eslint-disable-next-line react-hooks/set-state-in-effect
    if (pending) setPendingPrompt(pending);
  }, []);

  useEffect(() => {
    if (!pendingPrompt || !prefillInputRef.current) return;
    prefillInputRef.current(pendingPrompt);
    // eslint-disable-next-line react-hooks/set-state-in-effect
    setPendingPrompt(null);
  }, [pendingPrompt, topic, sessionError, sessionLoading]);

  // A point crossing into "mastered" is the one real payoff this screen
  // offers, and the backend does not emit a "just mastered" event to key
  // off — every mastery write lands as the same generic revision bump.
  // Diffing status transitions on each refetch catches it regardless of
  // *why* the map changed: the tutor's grade tool, a learner's own
  // override, a stale poll finally catching up.
  const priorPointStatusRef = useRef<Map<string, string> | null>(null);
  const celebrationCounterRef = useRef(0);
  const [celebration, setCelebration] = useState<{
    key: number;
    pointId: string;
  } | null>(null);
  useEffect(() => {
    if (!topic) return;
    const nextStatus = new Map<string, string>();
    for (const region of topic.map.modules) {
      for (const point of region.knowledge_points) {
        nextStatus.set(point.id, point.status);
      }
    }
    const priorStatus = priorPointStatusRef.current;
    priorPointStatusRef.current = nextStatus;
    if (!priorStatus) return;
    for (const region of topic.map.modules) {
      for (const point of region.knowledge_points) {
        const before = priorStatus.get(point.id);
        if (before && before !== "mastered" && point.status === "mastered") {
          celebrationCounterRef.current += 1;
          setCelebration({
            key: celebrationCounterRef.current,
            pointId: point.id,
          });
          return;
        }
      }
    }
  }, [topic]);

  const submit = useCallback(
    (value: string) => {
      const content = value.trim();
      if (!content || state.isStreaming || sessionLoading || sessionError) return false;
      sendMessage(content);
      return true;
    },
    [sendMessage, sessionError, sessionLoading, state.isStreaming]
  );

  // Answering a question card starts the next turn: posing the question ended
  // the one that asked. Gated exactly like the composer, because a path admits
  // one live turn at a time — submitting into a running one is refused by the
  // backend, and returning ``false`` here reopens the card instead of showing
  // the learner that refusal.
  const answerMasteryQuestion = useCallback(
    (answer: {
      questionId: string;
      text: string;
      answers?: Array<{ questionId: string; text: string }>;
    }) => {
      const text = answer.text.trim();
      if (!text || state.isStreaming || sessionLoading || sessionError) {
        return false;
      }
      sendMessage(text, undefined, undefined, undefined, undefined, {
        masteryAnswer: {
          question_id: answer.questionId,
          text,
          ...(answer.answers
            ? {
                answers: Object.fromEntries(
                  answer.answers.map((item) => [item.questionId, item.text])
                ),
              }
            : {}),
        },
      });
      shouldAutoScrollRef.current = true;
      return true;
    },
    [sendMessage, sessionError, sessionLoading, shouldAutoScrollRef, state.isStreaming]
  );

  // Declining a question is a turn too: the engine holds one open question per
  // path, so a question left open is the one the tutor poses again next round.
  const skipMasteryQuestion = useCallback(
    (questionId: string) => {
      if (!questionId || state.isStreaming || sessionLoading || sessionError) {
        return false;
      }
      sendMessage(t("Let's skip this question."), undefined, undefined, undefined, undefined, {
        masterySkip: { question_id: questionId },
      });
      shouldAutoScrollRef.current = true;
      return true;
    },
    [sendMessage, sessionError, sessionLoading, shouldAutoScrollRef, state.isStreaming, t]
  );

  const startFromPrompt = useCallback(
    (prompt: string) => {
      if (workspaceActionNeedsConfiguration(state.activeCapability)) {
        prefillInputRef.current?.(prompt);
        return;
      }
      submit(prompt);
    },
    [state.activeCapability, submit]
  );

  useMasteryOpening({
    pathId,
    topicReady: Boolean(topic),
    hasMessages,
    sessionLoading,
    sessionError,
    sessionMode,
    isStreaming: state.isStreaming,
    submit,
  });

  // There is no mode switch on this screen. The redesign has exactly one
  // tab bar — Study, Review, Outline — and those are views, not tutor modes.
  // Which mode the conversation is in still decides what the tutor may do and
  // how this screen presents itself; the tutor changes it with its own
  // ``mastery_mode`` tool, and a new conversation picks its starting mode from
  // where it was opened.
  const copyAssistantMessage = useCallback((content: string) => copyText(content), []);
  // The bar holds the location and three control groups (review cards, mode,
  // panel + progress). From `lg` down that is more than one row of a 52px
  // bar, and the actions then stack into a column, so the session keeps its
  // own header row, which has the width for all of them.

  if (!topic && !topicError) {
    return (
      <div className="flex h-full items-center justify-center text-[var(--muted)]">
        <Loader2 className="h-5 w-5 animate-spin" />
      </div>
    );
  }

  if (!topic) {
    return (
      <div className="flex h-full flex-col items-center justify-center px-6 text-center">
        <MapIcon className="h-10 w-10 text-[var(--muted)] opacity-40" />
        <h1 className="mt-4 font-serif text-lg font-semibold text-[var(--ink)]">
          {t("This learning map could not be found")}
        </h1>
        <p className="mt-2 text-sm text-[var(--muted)]">{topicError}</p>
        <Link href={scopedUrl(MASTERY_HOME)} className="btn-primary mt-5">
          {t("Back to topics")}
        </Link>
      </div>
    );
  }

  const displayName = topicDisplayName(topic, t);
  const waypoint = currentWaypoint(topic, displayName, t);
  const completed = topic.map.counts.mastered;
  const total = topic.map.counts.total;

  return (
    <main className="flex h-full min-h-0 flex-col overflow-hidden">
      {/* The mockup's header. The path bar this header used to hand its
          location to is gone with the sidebar, so it always owns the row: the
          way back, the brand, the path with the waypoint under it, then the
          controls. Keeping the waypoint here rather than in a page bar is also
          what makes the header legible on its own — "Zephyr RTOS / Compare the
          tutorial exercises..." says where you are without a second surface. */}
      <header className="thread-head">
        <div className="head-row">
          <Tooltip label={t("Learning topics")} side="bottom">
            <Link
              href={scopedUrl(MASTERY_HOME)}
              className="back-link"
              aria-label={t("Learning topics")}
            >
              <ArrowLeft className="h-4 w-4" />
            </Link>
          </Tooltip>
          <Link href={scopedUrl(MASTERY_HOME)} className="brand">
            <Image
              src="/brand/color-logo.png"
              alt=""
              width={27}
              height={27}
              className="h-[27px] w-[27px] rounded-[7px]"
            />
          </Link>
          <div className="thread-title min-w-0">
            {/* The path name stays renameable here: the overview page that
                used to host the editor is gone, and the title is the one
                place every session screen already shows it. */}
            <PathTitle
              displayName={displayName}
              storedName={topic.name}
              onRename={renameTopic}
              titleClass="max-w-[38vw] truncate text-[15px] font-bold tracking-[-0.005em] text-[var(--ink)]"
            />
            {sessionMode === "study" ? (
              <span className="mod">
                {" / "}
                <span className="inline-block max-w-[34vw] truncate align-bottom">
                  {waypoint.name}
                </span>
              </span>
            ) : null}
          </div>

          {/* The three views and the path count. Panel toggles live on the
              viewport edges (panelDock below), as in the redesign. */}
          <div className="panels">
            <SessionTabs view={view} onSelect={selectView} reviewCount={review.pile?.count ?? 0} />
            <span className="ml-1 flex shrink-0 items-center gap-1.5">
              <ProgressRing
                value={total ? completed / total : 0}
                size={22}
                stroke={2}
                showLabel={false}
              />
              <span className="text-[12px] tabular-nums text-[var(--muted)]">
                {completed}/{total}
              </span>
            </span>
            <ThemeToggle />
          </div>
        </div>
      </header>

      {/* Panel toggles as slim tabs on the viewport edges, centred
          vertically — the redesign's dock. Left hides the outline rail
          completely; right hides the session-stats column. Both choices
          persist across sessions. */}
      <div id="panelDock" aria-label={t("Panels")}>
        <button
          type="button"
          className="panelbtn"
          data-panel="left"
          aria-pressed={outlineOpen}
          title={outlineOpen ? t("Hide the outline") : t("Show the outline")}
          aria-label={outlineOpen ? t("Hide the outline") : t("Show the outline")}
          onClick={toggleOutline}
        >
          <svg
            viewBox="0 0 24 24"
            width="16"
            height="16"
            fill="none"
            stroke="currentColor"
            strokeWidth="1.7"
            strokeLinecap="round"
            strokeLinejoin="round"
            aria-hidden="true"
          >
            <rect x="3" y="4.5" width="18" height="15" rx="2.5" />
            <path d="M9 4.5v15" className="pb-line" />
          </svg>
        </button>
        <button
          type="button"
          className="panelbtn"
          data-panel="right"
          aria-pressed={sideOpen}
          title={sideOpen ? t("Hide the session panel") : t("Show the session panel")}
          aria-label={sideOpen ? t("Hide the session panel") : t("Show the session panel")}
          onClick={toggleSide}
        >
          <svg
            viewBox="0 0 24 24"
            width="16"
            height="16"
            fill="none"
            stroke="currentColor"
            strokeWidth="1.7"
            strokeLinecap="round"
            strokeLinejoin="round"
            aria-hidden="true"
          >
            <rect x="3" y="4.5" width="18" height="15" rx="2.5" />
            <path d="M15 4.5v15" className="pb-line" />
          </svg>
        </button>
      </div>

      <div
        className={`layout session-layout${
          view === "study" && sideOpen ? "" : " side-hidden"
        }${outlineOpen ? "" : " rail-hidden"}`}
      >
        <aside className="hidden xl:flex">
          <StudyOutline
            topic={topic}
            currentPointId={waypoint.id}
            justMasteredId={celebration?.pointId ?? null}
          />
        </aside>

        <section className="chatcol session-col">
          {/* Review and Outline render only while selected. Study mounts
              on first visit and stays mounted (hidden) after that, because
              rebuilding the transcript DOM on every return cost seconds;
              only the latest history page renders at all now, and older
              pages load on scroll-up. Scroll offsets restore from refs on
              return, the review draft lives in this component, and the
              composer stays mounted inside the study column so its draft
              survives a tab switch too. */}
          <div
            className="flex min-h-0 flex-1 flex-col"
            style={{ display: view === "study" ? "flex" : "none" }}
          >
            {studyVisited ? (
            <div className="relative min-h-0 flex-1">
              <div
                ref={messagesContainerRef}
                // Opts this scrollport into the global `overflow-anchor: none`
                // rule; without it the browser's own scroll anchoring fights
                // the pin every time a code block or KaTeX span reflows.
                data-chat-scroll-root="true"
                onScroll={() => {
                  const container = messagesContainerRef.current;
                  if (!container) return;
                  // A scroll event fired while the column is hidden (the
                  // browser zeroes scrollTop for display:none) must not
                  // overwrite the offset saved while the reader was here.
                  if (view !== "study") return;
                  studyScrollTopRef.current = container.scrollTop;
                  if (
                    container.scrollTop < 300 &&
                    state.hasOlderMessages &&
                    !state.loadingOlderMessages
                  ) {
                    void handleLoadOlderMessages();
                  }
                  // Dock and fold, as in the mockup: a section's gate card
                  // sticks at the scrollport top while its own messages pass
                  // under it, folded to its bar. Class toggles only — no
                  // state, no re-render. A card being pushed out by the next
                  // section reads past-the-top, which also counts as stuck.
                  if (gateCardsRef.current.size) {
                    const rootTop = container.getBoundingClientRect().top;
                    for (const gate of gateCardsRef.current) {
                      gate.classList.toggle(
                        "slim",
                        gate.getBoundingClientRect().top <= rootTop + 1
                      );
                    }
                  }
                  const distanceFromBottom =
                    container.scrollHeight - container.scrollTop - container.clientHeight;
                  // Arm-only while streaming: position alone should never
                  // RELEASE the pin mid-turn (a gesture already does that,
                  // unconditionally, inside the hook) — only ever confirm the
                  // user scrolled back down to resume following.
                  if (distanceFromBottom < 80) {
                    shouldAutoScrollRef.current = true;
                  } else if (!state.isStreaming) {
                    handleMessagesScroll();
                  }
                }}
                className="h-full overflow-y-auto [scrollbar-gutter:stable]"
              >
                {/* No horizontal padding: the transcript and the composer
                    below share the study column's own edges, so every
                    card, table and paragraph lines up with the reply box.
                    The page around the column supplies the outer gutter. */}
                <div
                  data-chat-column="true"
                  className="mx-auto w-[80%] pb-3 pt-7"
                >
                  {/* What this sitting is not. It stays visible for the whole
                    conversation rather than only on the empty state: the
                    question "have we started learning yet?" is asked by
                    someone scrolled halfway down, not by someone looking at a
                    blank screen. */}
                  {MODE_PRESENTATION[sessionMode].noteKey && (
                    <p className="mb-6 rounded-xl bg-[rgb(var(--dt-ink,55_53_47)/0.035)] px-3.5 py-2.5 text-[12px] leading-5 text-[var(--muted-foreground)]">
                      {t(MODE_PRESENTATION[sessionMode].noteKey)}
                    </p>
                  )}
                  {sessionLoading ? (
                    <div className="flex min-h-[45vh] flex-col items-center justify-center text-sm text-[var(--muted-foreground)]">
                      <Loader2 className="mb-3 h-5 w-5 animate-spin" />
                      {t("Reopening this session…")}
                    </div>
                  ) : sessionError ? (
                    <div className="mx-auto mt-20 max-w-md rounded-xl border border-red-500/20 bg-red-500/5 p-6 text-center">
                      <MessageCircle className="mx-auto h-8 w-8 text-red-500/60" />
                      <h2 className="mt-3 text-sm font-semibold">
                        {t("The session did not open")}
                      </h2>
                      <p className="mt-2 text-xs leading-5 text-[var(--muted-foreground)]">
                        {sessionError}
                      </p>
                      <Link
                        href={masterySessionsRoute(pathId)}
                        className="mt-4 inline-flex rounded-xl bg-[var(--primary)] px-3 py-2 text-xs font-medium text-[var(--primary-foreground)]"
                      >
                        {t("Start a new session")}
                      </Link>
                    </div>
                  ) : !hasMessages ? (
                    // Reached only when nothing was sent for the learner — a
                    // study conversation, or an opening the send refused. It
                    // therefore has to offer a way in rather than describing
                    // work that is not happening: a screen that claims the tutor
                    // is reading while nothing runs is the one state this
                    // surface must never reach, and it reached it twice.
                    <div className="mx-auto flex min-h-[54vh] max-w-2xl flex-col items-center justify-center text-center">
                      <div className="text-[12px] text-[var(--muted-foreground)]">
                        {sessionMode === "study" ? t("Next up") : t("Start here")}
                      </div>
                      <h2 className="mt-1.5 font-serif text-[20px] font-semibold tracking-[-0.01em] text-[var(--foreground)]">
                        {sessionMode === "study"
                          ? waypoint.name
                          : t(MODE_PRESENTATION[sessionMode].emptyTitleKey)}
                      </h2>
                      <p className="mt-2 max-w-xl text-sm leading-6 text-[var(--muted-foreground)]">
                        {t(MODE_PRESENTATION[sessionMode].emptyBodyKey)}
                      </p>
                      <div className="mt-7 grid w-full gap-2 sm:grid-cols-3">
                        {STARTERS[sessionMode].map((starter) => {
                          const Icon = starter.icon;
                          const label = t(starter.key);
                          return (
                            <button
                              key={starter.key}
                              type="button"
                              onClick={() => startFromPrompt(label)}
                              disabled={state.isStreaming || sessionLoading}
                              className="group rounded-[14px] bg-[rgb(var(--dt-ink,55_53_47)/0.03)] p-4 text-left transition hover:-translate-y-0.5 hover:bg-[rgb(var(--dt-ink,55_53_47)/0.055)] disabled:opacity-50"
                            >
                              <Icon className="h-4 w-4 text-[var(--primary)]" />
                              <span className="mt-3 block text-xs font-medium leading-5 text-[var(--foreground)]">
                                {label}
                              </span>
                            </button>
                          );
                        })}
                      </div>
                    </div>
                  ) : (
                    <div className="space-y-9">
                      {sessionMode === "outline" && total > 0 && (
                        // The outline exists, so this sitting has produced what
                        // it was opened for. Learning happens in a different
                        // kind of session, and nothing on this screen would
                        // otherwise tell the learner that — they would keep
                        // typing here and wonder why they were never taught.
                        <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-[var(--primary)]/25 bg-[var(--primary)]/[0.06] px-4 py-3">
                          <div className="min-w-0">
                            <p className="text-[13px] font-medium text-[var(--foreground)]">
                              {t("Your outline is ready — {{count}} knowledge points", {
                                count: total,
                              })}
                            </p>
                            <p className="mt-0.5 text-[12px] leading-5 text-[var(--muted-foreground)]">
                              {t(
                                "Keep refining it here, or open a learning session to start working through it."
                              )}
                            </p>
                          </div>
                          <Link
                            href={masterySessionRoute(pathId, "study")}
                            className="inline-flex h-9 shrink-0 items-center gap-1.5 rounded-lg bg-[var(--primary)] px-3.5 text-[13px] font-medium text-[var(--primary-foreground)] transition hover:opacity-90"
                          >
                            {t("Start learning")}
                            <ArrowRight className="h-3.5 w-3.5" />
                          </Link>
                        </div>
                      )}
                      <ChatMessageList
                        messages={state.messages}
                        isStreaming={state.isStreaming}
                        sessionId={state.sessionId}
                        language={state.language}
                        onCopyAssistantMessage={copyAssistantMessage}
                        canResendLastTurn={state.lastTurnFailed}
                        onResendLastTurn={resendLastMessage}
                        onDeleteTurn={deleteTurn}
                        onDiscardFailedSubmission={discardFailedSubmission}
                        onRetryFailedSubmission={retryFailedSubmission}
                        selectedBranches={state.selectedBranches}
                        onEditMessage={editMessage}
                        onSwitchBranch={switchBranch}
                        onSubmitUserReply={submitUserReply}
                        onAnswerMasteryQuestion={answerMasteryQuestion}
                        onSkipMasteryQuestion={skipMasteryQuestion}
                        onPreviewAttachment={handlePreviewMessageAttachment}
                        onLoadMessageTrace={handleLoadMessageTrace}
                        onReleaseMessageTrace={handleReleaseMessageTrace}
                        availableKbNames={availableKbNames}
                        kbDisplayNames={kbDisplayNames}
                        showModeBadge={false}
                        objectiveKeyForMessage={
                          sessionMode === "study" ? objectiveKeyForMessage : undefined
                        }
                        renderObjectiveCard={
                          sessionMode === "study" ? renderObjectiveCard : undefined
                        }
                      />
                    </div>
                  )}
                  <div ref={messagesEndRef} className="h-px" />
                </div>
              </div>
              <TurnNavigator
                entries={chatOutline}
                scrollRootRef={messagesContainerRef}
                onJump={jumpToTurn}
                onJumpToBottom={resumeFollowingLatest}
              />
              {state.loadingOlderMessages ? (
                <div
                  className="pointer-events-none absolute inset-x-0 top-3 z-20 flex justify-center"
                  role="status"
                >
                  <span className="flex items-center gap-2 rounded-full border border-[var(--line)] bg-[var(--card)]/90 px-3.5 py-1.5 text-[12px] font-medium text-[var(--muted-foreground)] shadow-sm backdrop-blur">
                    <Loader2 aria-hidden className="size-3.5 animate-spin" />
                    {t("Loading earlier turns…")}
                  </span>
                </div>
              ) : null}
            </div>
            ) : null}
            {!sessionError && (
              <div
                ref={composerBoxRef}
                className="mx-auto w-[80%] shrink-0 bg-transparent"
              >
                {review.pinned ? (
                  <PinnedReviewCardView
                    pinned={review.pinned}
                    grade={review.grade}
                    error={review.error}
                    busy={review.answerBusy}
                    onPutBack={handlePutBack}
                  />
                ) : null}
                {/* Turn status ("Finding sources for this teaching step", …)
                  renders in the assistant message's own activity header, not
                  in a detached row above the composer: the header travels
                  with the message, sits beside the orb and the elapsed
                  clock, and settles to "responded." when the turn ends. */}
                <MasteryComposer
                  placeholder={t("Reply about “{{waypoint}}”", {
                    // The mockup truncates its placeholder where the objective
                    // name runs long; a wrapped second line only clipped.
                    waypoint: (() => {
                      // Shorter still on a phone, where the wide cut wraps
                      // to a clipped second line.
                      const limit =
                        typeof window !== "undefined" &&
                        window.matchMedia("(max-width: 640px)").matches
                          ? 12
                          : 52;
                      return waypoint.name.length > limit
                        ? `${waypoint.name.slice(0, limit)}…`
                        : waypoint.name;
                    })(),
                  })}
                  disabled={sessionLoading}
                  prefillInputRef={prefillInputRef}
                  pinnedCard={Boolean(review.pinned)}
                  onReviewAnswer={review.answerPinned}
                  reviewAnswerBusy={review.answerBusy}
                />
              </div>
            )}{" "}
          </div>
          <div
            ref={reviewScrollRef}
            className="session-view-scroll"
            style={{ display: view === "review" ? "block" : "none" }}
            onScroll={() => {
              if (reviewScrollRef.current) {
                reviewScrollTopRef.current = reviewScrollRef.current.scrollTop;
              }
            }}
          >
            {view === "review" ? (
            <SessionReviewView
              pile={review.pile}
              pinned={review.pinned}
              grade={review.grade}
              error={review.error}
              busy={review.answerBusy}
              disabled={state.isStreaming || sessionLoading || Boolean(sessionError)}
              pendingStudyQuestion={
                topic.next.action === "answer_pending" &&
                topic.next.session_id === (state.sessionId ?? "")
              }
              retentionPercent={Math.round((topic.review_settings?.desired_retention ?? 0.9) * 100)}
              onPop={handlePopCard}
              onClear={handleClearCard}
              onCheckNow={handleCheckNow}
              onClearPile={handleClearPile}
              onCancelPreparation={handleCancelPreparation}
              onAnswer={handleReviewAnswer}
              onPutBack={handlePutBack}
              draft={reviewDraft}
              onDraftChange={setReviewDraft}
            />
            ) : null}
          </div>
          <div
            ref={outlineScrollRef}
            className="session-view-scroll"
            style={{ display: view === "outline" ? "block" : "none" }}
            onScroll={() => {
              if (outlineScrollRef.current) {
                outlineScrollTopRef.current = outlineScrollRef.current.scrollTop;
              }
            }}
          >
            {view === "outline" ? (
            <SessionOutlineView
              topic={topic}
              displayName={displayName}
              currentPointId={waypoint.id}
            />
            ) : null}
          </div>
        </section>
        <SessionSideStats
          topic={topic}
          grades={sessionGrades}
          messageCount={state.messagesTotal ?? state.messages.length}
          waypointId={waypoint.id}
        />
      </div>

      {celebration && (
        <LevelUpCelebration key={celebration.key} onDone={() => setCelebration(null)} />
      )}
      <SessionViewerPanel
        ref={viewerPanelRef}
        open={viewerOpen}
        sessionId={state.sessionId}
        activity={sessionActivity}
        onClose={() => setViewerOpen(false)}
        onAutoOpen={() => setViewerOpen(true)}
      />
      {review.popup ? (
        <ReviewCardsPopup
          popup={review.popup}
          offset={composerHeight + 20}
          onOpen={() => {
            review.closePopup(true);
            selectView("review");
          }}
          onMute={() => review.closePopup(true)}
        />
      ) : null}
      <ChatViewerBridges viewerPanelRef={viewerPanelRef} />
    </main>
  );
}
