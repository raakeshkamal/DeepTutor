"use client";

import { useTranslation } from "react-i18next";

export type SessionView = "study" | "review" | "outline";

/**
 * The three views of one mastery session, as the redesign mockup's tabs.
 *
 * Study is the conversation. Review is the spaced-repetition card pile for
 * this path. Outline is the whole map. They are views of the same sitting, not
 * three conversations, so switching between them never starts or ends a turn
 * and never changes what the tutor may do — that separate choice (design the
 * outline with the tutor, or be taught) is the tutor-mode switch inside the
 * Study view.
 *
 * The review count rides on the tab itself. A pile of due cards is the one
 * thing on this screen that needs the learner even when they came to study, so
 * it stays visible whichever view is open, the way the mockup's badge does.
 */
export function SessionTabs({
  view,
  onSelect,
  reviewCount,
}: {
  view: SessionView;
  onSelect: (next: SessionView) => void;
  reviewCount: number;
}) {
  const { t } = useTranslation();
  // The masteryMode keys, not the bare words: "Review" already exists in the
  // product meaning proofread, and reusing it translated this tab wrongly
  // elsewhere (see MASTERY_MODE_LABELS in lib/mastery-mode.ts).
  const tabs: Array<{ id: SessionView; label: string }> = [
    { id: "study", label: t("masteryMode.study") },
    { id: "review", label: t("masteryMode.review") },
    { id: "outline", label: t("masteryMode.outline") },
  ];
  return (
    <div role="tablist" aria-label={t("Session views")} className="mode-tabs">
      {tabs.map((tab) => (
        <button
          key={tab.id}
          type="button"
          role="tab"
          aria-selected={view === tab.id}
          onClick={() => onSelect(tab.id)}
          className={view === tab.id ? "active" : undefined}
        >
          {tab.label}
          {tab.id === "review" && reviewCount > 0 ? (
            <span className="badge">{reviewCount}</span>
          ) : null}
        </button>
      ))}
    </div>
  );
}
