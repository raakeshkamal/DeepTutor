import { useMemo, useRef } from "react";

import type { StreamEvent } from "@/features/chat/model/protocol";

/**
 * The ``tool_result`` events of a transcript, reusing the previous array while
 * those events stay the same.
 *
 * A streamed text token replaces the message list and its last message, but
 * the events already received remain the same objects. Returning the same
 * array keeps derived mastery collections (grades, skips, rejections) at the
 * same identity, so memoised message rows and side panels do not re-render on
 * every token.
 */
export function useStableToolResultEvents(
  messages: ReadonlyArray<{ events?: StreamEvent[] }>,
): StreamEvent[] {
  const previousRef = useRef<StreamEvent[]>([]);
  return useMemo(() => {
    const next: StreamEvent[] = [];
    for (const message of messages) {
      for (const event of message.events ?? []) {
        if (event.type === "tool_result") next.push(event);
      }
    }
    const previous = previousRef.current;
    if (
      previous.length === next.length &&
      previous.every((event, index) => event === next[index])
    ) {
      return previous;
    }
    previousRef.current = next;
    return next;
  }, [messages]);
}
