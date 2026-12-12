"use client";

import { useTranslation } from "react-i18next";
import Tooltip from "@/shared/ui/Tooltip";

import { MASTERY_MODES, MASTERY_MODE_LABELS, type MasteryMode } from "@/lib/mastery-mode";

/**
 * The two things a mastery conversation can be doing, with the live one marked.
 *
 * Drawn as the redesign mockup's `.mode-tabs`: one inset pill group in the
 * header, the live mode as the raised segment. The mockup's own stylesheet
 * paints it, so this file only chooses the classes.
 *
 * Both modes are shown, not just the current one. The mode decides which tools
 * the tutor may use, so it is the answer to "why can it not just fix that for
 * me" — and a learner can only ask that question if they can see the other
 * modes exist. Naming only the current one makes the mode look like a status
 * readout instead of a control.
 *
 * The active segment is raised, not coloured, for the same reason the mockup
 * gives its tabs no accent: the rust primary belongs to the one button that
 * moves the lesson forward. A mode is a place, not an action.
 */
export function ModeSwitch({
  mode,
  onSelect,
  disabled = false,
  className = "",
}: {
  mode: MasteryMode;
  onSelect: (next: MasteryMode) => void;
  /** A turn is live: its tool surface was decided when it started. */
  disabled?: boolean;
  className?: string;
}) {
  const { t } = useTranslation();
  // Review is a card the learner chooses. It is no longer a chat mode.
  const modes = MASTERY_MODES.filter((candidate) => candidate !== "review");
  const activeMode = mode === "review" ? "study" : mode;

  return (
    <div
      role="group"
      aria-label={t("Conversation mode")}
      className={`mode-tabs ${className}`.trim()}
    >
      {modes.map((candidate) => {
        const active = candidate === activeMode;
        return (
          <Tooltip
            key={candidate}
            label={
              disabled
                ? t("Wait for the tutor to finish before changing mode")
                : t(MASTERY_MODE_LABELS[candidate])
            }
          >
            <button
              type="button"
              onClick={() => !active && onSelect(candidate)}
              disabled={disabled || active}
              aria-pressed={active}
              className={active ? "active" : undefined}
            >
              {t(MASTERY_MODE_LABELS[candidate])}
            </button>
          </Tooltip>
        );
      })}
    </div>
  );
}
