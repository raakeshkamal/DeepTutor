import { render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import type { StreamEvent } from "@/features/chat/model/protocol";
import { StreamingStatus } from "@/features/chat/trace/TracePresentation";

vi.mock("react-i18next", () => ({
  useTranslation: () => ({
    t: (key: string, opts?: Record<string, unknown>) =>
      typeof opts?.name === "string" ? key.replace("{{name}}", opts.name) : key,
  }),
}));
vi.mock("@/components/common/MarkdownRenderer", () => ({ default: () => null }));

const now = () => Date.now() / 1000;

/** One untagged preparation step, exactly as ``prepare_lesson`` publishes it. */
function preparation(content: string): StreamEvent {
  return {
    type: "progress",
    source: "mastery_path",
    stage: "responding",
    content,
    timestamp: now(),
    metadata: { current: 0, total: 0 },
  };
}

function event(type: StreamEvent["type"], content = ""): StreamEvent {
  return { type, source: "mastery_path", stage: "responding", content, timestamp: now(), metadata: {} };
}

describe("Mastery lesson-preparation status in the message header", () => {
  it("shows the current preparation step beside the orb while the turn runs", () => {
    render(
      <StreamingStatus
        isStreaming
        events={[
          event("tool_call"),
          preparation("Checking selected lesson sources and page references"),
          preparation("Finding sources for this teaching step"),
        ]}
      />,
    );
    expect(screen.getByText("Finding sources for this teaching step…")).toBeInTheDocument();
  });

  it("hands the header back to the mode label once the turn speaks again", () => {
    render(
      <StreamingStatus
        isStreaming
        events={[preparation("Finding sources for this teaching step"), event("content", "Here is the lesson.")]}
        content="Here is the lesson."
      />,
    );
    expect(screen.queryByText("Finding sources for this teaching step…")).toBeNull();
  });

  it("ignores dispatch-internal progress rows, which belong to trace groups", () => {
    render(
      <StreamingStatus
        isStreaming
        events={[
          {
            ...preparation("Query: photosynthesis"),
            metadata: { trace_kind: "call_status", call_state: "running" },
          },
        ]}
      />,
    );
    expect(screen.queryByText("Query: photosynthesis…")).toBeNull();
  });

  it("never shows a preparation step after the turn has settled", () => {
    render(
      <StreamingStatus
        isStreaming={false}
        content="Here is the lesson."
        events={[preparation("Finding sources for this teaching step"), event("content", "Here is the lesson.")]}
      />,
    );
    expect(screen.queryByText("Finding sources for this teaching step…")).toBeNull();
  });
});
