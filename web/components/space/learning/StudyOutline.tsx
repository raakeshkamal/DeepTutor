"use client";

/**
 * The study screen's outline rail.
 *
 * Drawn as the redesign mockup's `.card.rail`: a card with its own heading row
 * ("Outline" and the count), then one section per module. The module number and
 * title hang above a list of knowledge points, each led by the same small
 * mastery ring the rest of the product uses.
 *
 * The previous version was a rail of dots on a hairline spine. It read as
 * peripheral, which was the intent, but it also dropped the card the mockup
 * gives it — and on a page that now spans the full window, a column of
 * unboxed text beside a white conversation column looked like an accident
 * rather than a second panel.
 *
 * Hiding this rail is the slim edge tab's job (see MasteryStudy), as in the
 * mockup: the rail hides completely rather than collapsing to a strip, and
 * its head carries only the count.
 *
 * Two things stay from the old version because they were right: the ring still
 * comes from `MasteryRing`, so a score looks the same here as on the topic
 * page, and the current waypoint is highlighted rather than linked — this rail
 * says where you are, it is not a way to jump somewhere else mid-turn.
 */

import { memo } from "react";
import { useTranslation } from "react-i18next";

import { masteryLabel } from "@/lib/mastery-score";
import type { MasteryTopic } from "@/lib/learning-api";
import { MasteryRing } from "./MasteryRing";

/** Tone by mastery. The mockup uses four tones; keeping the mapping in one
 *  place means the rail, the rings and any future surface agree. */
function toneFor(mastery: number, mastered: boolean): string {
  if (mastered) return "tone-green";
  if (mastery >= 0.6) return "tone-blue";
  if (mastery > 0) return "tone-red";
  return "tone-none";
}

function StudyOutlineView({
  topic,
  currentPointId,
  justMasteredId,
}: {
  topic: MasteryTopic;
  /** The waypoint the tutor is on — highlighted, never a link. */
  currentPointId: string;
  /** Knowledge point that just cleared its gate, for the arrival animation. */
  justMasteredId?: string | null;
}) {
  const { t } = useTranslation();
  const { mastered, total } = topic.map.counts;

  return (
    <div className="card rail">
      <div className="rail-scroll">
        <div className="rail-head">
          <span className="rail-count ml-auto">
            {mastered}/{total}
          </span>
        </div>
        <nav aria-label={t("Outline")}>
          {topic.map.modules.map((module, index) => (
            <section key={module.id} className="omod2">
              <div className="omodhead">
                <span className="omnum">{String(index + 1).padStart(2, "0")}</span>
                <h2 className="omtitle">{module.name}</h2>
              </div>
              <ul className="olist2">
                {module.knowledge_points.map((point) => {
                  const current = point.id === currentPointId;
                  const justMastered = point.id === justMasteredId;
                  return (
                    <li
                      key={point.id}
                      className={`oitem${current ? " here" : ""}${
                        justMastered ? " mastery-just-mastered-row" : ""
                      }`}
                    >
                      <span className={`oring${justMastered ? " mastery-just-mastered-halo" : ""}`}>
                        <span
                          className={`ringwrap ${toneFor(point.mastery, point.status === "mastered")}`}
                          role="img"
                          aria-label={`${t("Mastery")}: ${masteryLabel(point.mastery)}`}
                        >
                          <MasteryRing
                            mastery={point.mastery}
                            title={`${t("Mastery")}: ${masteryLabel(point.mastery)}`}
                            size={16}
                          />
                        </span>
                      </span>
                      <span className="oname">{point.name}</span>
                    </li>
                  );
                })}
              </ul>
            </section>
          ))}
        </nav>
      </div>
    </div>
  );
}

/** Memoised: the parent re-renders on every streamed token and
 *  review poll, and this view's props only change when its own data does. */
export const StudyOutline = memo(StudyOutlineView);
