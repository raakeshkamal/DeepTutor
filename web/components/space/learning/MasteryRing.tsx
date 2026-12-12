"use client";

/**
 * A knowledge point's mastery as a bare ring.
 *
 * The ring is the boundary; the arc is the share of it the learner has earned.
 * No figure sits inside it: at rail sizes a number in the middle is decoration
 * that crowds the arc, and the mockup draws its rings bare. The score itself
 * still reaches the learner through the title, the gate bar and the outline
 * states. Colour comes from the rounded score, so the ring and any figure
 * elsewhere can never disagree: red at or below 0.5, green above 0.9, blue in
 * between. Both the outline and the study rail use this, so one score looks
 * the same wherever it appears.
 */

import { MASTERY_TONE_CLASS, masteryTenth, masteryTone } from "@/lib/mastery-score";

export function MasteryRing({
  mastery,
  title,
  size = 26,
}: {
  /** The score the tutor's assessments produced, 0 to 1. */
  mastery: number;
  /** Spoken as a tooltip, e.g. "Mastery: 0.7". */
  title: string;
  /** Outer diameter in pixels. The rail uses a smaller ring than the outline. */
  size?: number;
}) {
  const tenth = masteryTenth(mastery);
  const color = MASTERY_TONE_CLASS[masteryTone(tenth)];
  const stroke = size >= 24 ? 2.5 : 2;
  const radius = (size - stroke) / 2;
  const circumference = 2 * Math.PI * radius;

  return (
    <span
      className={`relative flex shrink-0 items-center justify-center ${color}`}
      style={{ width: size, height: size }}
      title={title}
    >
      <svg
        width={size}
        height={size}
        viewBox={`0 0 ${size} ${size}`}
        className="-rotate-90 transition-[stroke] duration-300"
        aria-hidden="true"
      >
        <circle
          cx={size / 2}
          cy={size / 2}
          r={radius}
          fill="none"
          stroke="currentColor"
          strokeWidth={stroke}
          opacity={0.18}
        />
        <circle
          cx={size / 2}
          cy={size / 2}
          r={radius}
          fill="none"
          stroke="currentColor"
          strokeWidth={stroke}
          strokeLinecap="round"
          strokeDasharray={circumference}
          strokeDashoffset={circumference * (1 - tenth)}
          // The arc animates, so a score that arrives live reads as a change
          // rather than a silently different number.
          className="transition-[stroke-dashoffset] duration-500 ease-out"
        />
      </svg>

    </span>
  );
}
