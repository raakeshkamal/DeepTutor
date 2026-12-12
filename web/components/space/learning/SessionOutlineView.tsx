"use client";

import { memo } from "react";
import { useTranslation } from "react-i18next";

import type { MasteryTopic } from "@/lib/learning-api";
import { masteryLabel } from "@/lib/mastery-score";

import { MasteryRing } from "./MasteryRing";

/**
 * The Outline tab: the whole path map, in the session shell.
 *
 * This is the mockup's outline view — one collapsible card per module, each
 * objective with the same ring the rail uses, its type, and where it stands.
 * The topic page keeps its richer board; this view is the map as it stands
 * right now, readable without leaving the conversation.
 *
 * The module holding the current objective starts open, so the view lands on
 * where the learner is instead of on the first module they finished months
 * ago. Every module can still be opened with its own header.
 */
function SessionOutlineViewView({
  topic,
  displayName,
  currentPointId,
}: {
  topic: MasteryTopic;
  displayName: string;
  currentPointId: string;
}) {
  const { t } = useTranslation();
  const { mastered, total } = topic.map.counts;
  const source = topic.sources.find((entry) => entry.label.trim());
  const sourceLabel = source?.label.trim();

  return (
    <section aria-label={t("Outline")}>
      <div className="viewhead">
        <div className="kick">{t("Outline")}</div>
        <h2>{displayName}</h2>
        <p className="viewsub">
          {t("{{modules}} modules · {{total}} objectives · {{mastered}} mastered.", {
            modules: topic.map.modules.length,
            total,
            mastered,
          })}
          {sourceLabel ? ` ${t("Built from “{{source}}”.", { source: sourceLabel })}` : ""}
        </p>
      </div>

      {topic.map.modules.map((mod, index) => {
        const open =
          index === 0 || mod.knowledge_points.some((point) => point.id === currentPointId);
        const done = mod.knowledge_points.filter((point) => point.status === "mastered").length;
        const pct = mod.knowledge_points.length
          ? Math.round((done / mod.knowledge_points.length) * 100)
          : 0;
        return (
          <details key={mod.id} className="omod" open={open || undefined}>
            <summary>
              <span className="onum">{index + 1}</span>
              <span className="otitle">{mod.name}</span>
              <span className="ocount">
                {done}/{mod.knowledge_points.length}
              </span>
              <span className="mini-bar">
                <span style={{ width: `${pct}%` }} />
              </span>
            </summary>
            {mod.knowledge_points.map((point) => {
              const state =
                point.status === "mastered"
                  ? t("Mastered")
                  : point.mastery > 0
                    ? t("{{mastery}} of {{gate}}", {
                        mastery: point.mastery.toFixed(2),
                        gate: "0.90",
                      })
                    : t("Not started");
              return (
                <div
                  key={point.id}
                  className={`oitem${point.id === currentPointId ? " here" : ""}`}
                >
                  <span
                    className="ringwrap"
                    role="img"
                    aria-label={`${t("Mastery")}: ${masteryLabel(point.mastery)}`}
                  >
                    <MasteryRing
                      mastery={point.mastery}
                      title={`${t("Mastery")}: ${masteryLabel(point.mastery)}`}
                      size={17}
                    />
                  </span>
                  <span className="oname">{point.name}</span>
                  <span className="otype">{point.type}</span>
                  <span className="ostate">{state}</span>
                </div>
              );
            })}
          </details>
        );
      })}
    </section>
  );
}

/** Memoised: the parent re-renders on every streamed token and
 *  review poll, and this view's props only change when its own data does. */
export const SessionOutlineView = memo(SessionOutlineViewView);
