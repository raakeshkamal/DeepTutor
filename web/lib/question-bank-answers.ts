/** Prefer the recorded assessment result over the legacy binary projection. */
export function questionResult(entry: { result?: string; is_correct: boolean }): string {
  return entry.result || (entry.is_correct ? "correct" : "incorrect");
}

export function questionResultBadge(entry: { result?: string; is_correct: boolean }): {
  label: string;
  className: string;
} {
  switch (questionResult(entry)) {
    case "partial":
      return { label: "Partially Correct", className: "bg-amber-100 text-amber-700 dark:bg-amber-950/30 dark:text-amber-400" };
    case "ungraded":
      return { label: "Not Graded", className: "bg-[var(--muted)] text-[var(--muted-foreground)]" };
    case "correct":
      return { label: "Correct", className: "bg-green-100 text-green-700 dark:bg-green-950/30 dark:text-green-400" };
    default:
      return { label: "Incorrect", className: "bg-red-100 text-red-700 dark:bg-red-950/30 dark:text-red-400" };
  }
}
