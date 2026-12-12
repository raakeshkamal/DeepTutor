"use client";

import { memo, type Ref } from "react";
import { useTranslation } from "react-i18next";

import type { MasteryTopic } from "@/lib/learning-api";

/**
 * The objective the tutor is on, with the gate that clears it.
 *
 * This is the mockup's `.gatehead` card, inline at the head of the thread.
 * As the transcript scrolls it docks under the header and folds to its bar
 * (MasteryStudy toggles `.slim` on scroll), so which objective this is, how
 * far to its gate, and why now stay a glance away at any scroll depth.
 *
 * The bar is honest about what each gate type reads. Memory and procedure
 * objectives clear on a mastery score, so they get the bar, the tick and the
 * "x of 0.90" score. Concept and design objectives clear when the learner
 * explains the idea and the tutor records it — practice answers never open
 * that gate, so drawing quiz accuracy as progress toward it would say "full,
 * yet not cleared". Those get the sentence instead of the bar, the same rule
 * ObjectiveDetail applies on the topic page.
 *
 * "Why this now" is the backend's own reason for pointing at this objective,
 * shown only when this objective is the one the backend is pointing at.
 */
function ObjectiveGateCardView({
  topic,
  waypointId,
  cardRef,
}: {
  topic: MasteryTopic;
  waypointId: string;
  /** Lets the study shell dock and fold this card on scroll, as the mockup does. */
  cardRef?: Ref<HTMLElement | null>;
}) {
  const { t } = useTranslation();

  let moduleIndex = -1;
  let position = 0;
  let moduleTotal = 0;
  let current: MasteryTopic["map"]["modules"][number]["knowledge_points"][number] | null = null;
  for (const [index, mod] of topic.map.modules.entries()) {
    const at = mod.knowledge_points.findIndex((kp) => kp.id === waypointId);
    if (at >= 0) {
      moduleIndex = index;
      position = at + 1;
      moduleTotal = mod.knowledge_points.length;
      current = mod.knowledge_points[at];
      break;
    }
  }
  if (!current || moduleIndex < 0) return null;
  const next = topic.next.knowledge_point_id === current.id ? topic.next : null;
  const qualitative = current.type === "concept" || current.type === "design";
  const mastered = current.status === "mastered";
  const threshold = next?.threshold ?? 0.9;
  const gateName = qualitative
    ? current.type === "design"
      ? t("design gate")
      : t("explanation gate")
    : current.type === "procedure"
      ? t("practice gate")
      : current.type === "memory"
        ? t("recall gate")
        : t("mastery gate");

  const sentence = mastered
    ? t("Mastered. This objective is complete.")
    : qualitative
      ? t("It opens when you can explain it in your own words and your tutor records that.")
      : current.mastery > 0 || current.status === "learning"
        ? t("Practising. Keep answering until the bar reaches the gate.")
        : t("Not started. The tutor teaches this before it grades it.");

  const pct = Math.max(0, Math.min(100, current.mastery * 100));

  return (
    <section ref={cardRef} className="gatehead" aria-label={t("Current objective")}>
      <div className="qhead">
        <span className="kick">
          {t("Objective {{position}} of {{total}} · Module {{module}}", {
            position,
            total: moduleTotal,
            module: moduleIndex + 1,
          })}
        </span>
        <span className="qcount">
          {current.type} · {gateName}
        </span>
      </div>
      <div className="gatetitle">{current.name}</div>
      {qualitative ? (
        <p className="gate-note m-0 text-[13.5px] leading-relaxed text-[var(--muted)]">
          <strong className="text-[var(--ink)]">
            {mastered ? t("Mastered.") : t("Explanation gate.")}
          </strong>{" "}
          {mastered ? t("This objective is complete.") : sentence}
        </p>
      ) : (
        <div className={`gateprog${mastered ? " ok" : ""}`}>
          <div className="gatesentence">
            {sentence}
            <span className="gscore">
              {current.mastery.toFixed(2)} of {threshold.toFixed(2)}
            </span>
          </div>
          <div className="gatebar">
            <div className="gatefill" style={{ width: `${pct}%` }} />
            <div className="gatetick" style={{ left: `${Math.round(threshold * 100)}%` }} />
          </div>
          <div className="gatelabels">
            <span>{t("mastery {{value}}", { value: current.mastery.toFixed(2) })}</span>
            <span>{t("gate {{value}}", { value: threshold.toFixed(2) })}</span>
          </div>
        </div>
      )}
      {next?.reason ? (
        <div className="whynow">
          <span className="arrow">↪</span>
          <span>
            <strong>{t("Why this now:")}</strong> {next.reason}
          </span>
        </div>
      ) : null}
    </section>
  );
}

/** Memoised: the parent re-renders on every streamed token and
 *  review poll, and this view's props only change when its own data does. */
export const ObjectiveGateCard = memo(ObjectiveGateCardView);
