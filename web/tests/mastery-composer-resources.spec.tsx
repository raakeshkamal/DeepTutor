import { act, fireEvent, render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { initI18n } from "@/i18n/init";

initI18n("en");

const captured = vi.hoisted(() => ({
  sendMessage: vi.fn(async () => true),
  submitUserReply: vi.fn(async () => true),
  cancelStreamingTurn: vi.fn(),
  streaming: false,
  messages: [] as never[],
  contextBudget: null as null | {
    window: number;
    used_tokens: number;
    free_tokens: number;
    segments: Array<{ key: string; tokens: number }>;
  },
}));

vi.mock("@/features/chat/ChatStateAdapter", () => ({
  useChatStateAdapter: () => ({
    state: {
      messages: captured.messages,
      contextBudget: captured.contextBudget,
      knowledgeBases: ["Zephyr KB"],
      isStreaming: captured.streaming,
    },
    sendMessage: captured.sendMessage,
    submitUserReply: captured.submitUserReply,
    cancelStreamingTurn: captured.cancelStreamingTurn,
  }),
}));

vi.mock("@/hooks/useWorkspaceChatActions", () => ({
  useWorkspaceChatActions: () => ({
    capabilities: [],
    activeCapabilityValue: "",
    selectCapability: () => undefined,
  }),
}));

vi.mock("@/lib/attachment-limits", () => ({
  useAttachmentLimits: () => ({
    maxFileBytes: 10 * 1024 * 1024,
    maxTotalBytes: 50 * 1024 * 1024,
  }),
}));

const { MasteryComposer } = await import(
  "@/components/space/learning/MasteryComposer"
);

describe("MasteryComposer (lightweight)", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    captured.streaming = false;
    captured.messages = [];
    captured.contextBudget = null;
  });

  it("renders only the reply box, budget chip slot, and send", () => {
    render(<MasteryComposer placeholder="Reply about “Zephyr”" />);
    expect(screen.getByRole("textbox")).toBeTruthy();
    expect(screen.getByRole("button", { name: "Send" })).toBeTruthy();
    // No attach button and no source-name label: the mockup row is the
    // input, the context budget chip, and the send button. Files attach
    // by paste and drop.
    expect(screen.queryByRole("button", { name: "Attach files" })).toBeNull();
    expect(screen.queryByText("Zephyr KB")).toBeNull();
    // The hidden shared-composer controls must not exist on this screen.
    expect(screen.queryByRole("button", { name: "Resources" })).toBeNull();
    expect(
      screen.queryByRole("button", { name: "Select model" }),
    ).toBeNull();
  });

  it("shows the context budget ring chip after a measured turn", () => {
    captured.messages = [{
      role: "assistant",
      events: [{
        type: "result",
        metadata: { metadata: { context_budget: {
          window: 200000,
          used_tokens: 6000,
          free_tokens: 194000,
          segments: [{ key: "messages", tokens: 6000 }],
        } } },
      }],
    }] as never;
    render(<MasteryComposer placeholder="Reply" />);
    expect(screen.getByText("3%")).toBeTruthy();
  });

  it("shows the server-seeded budget when previews carry none", () => {
    captured.contextBudget = {
      window: 1000000,
      used_tokens: 33437,
      free_tokens: 966563,
      segments: [{ key: "messages", tokens: 33437 }],
    };
    render(<MasteryComposer placeholder="Reply" />);
    expect(screen.getByText("3%")).toBeTruthy();
  });

  it("sends typed text on Enter", () => {
    render(<MasteryComposer placeholder="Reply" />);
    const box = screen.getByRole("textbox");
    fireEvent.change(box, { target: { value: "Hello tutor" } });
    fireEvent.keyDown(box, { key: "Enter" });
    expect(captured.sendMessage).toHaveBeenCalledWith("Hello tutor", []);
    expect((box as HTMLTextAreaElement).value).toBe("");
  });

  it("shows Stop instead of Send while streaming and blocks sending", () => {
    captured.streaming = true;
    render(<MasteryComposer placeholder="Reply" />);
    expect(screen.queryByRole("button", { name: "Send" })).toBeNull();
    const stop = screen.getByRole("button", { name: "Stop generating" });
    const box = screen.getByRole("textbox");
    fireEvent.change(box, { target: { value: "too soon" } });
    fireEvent.keyDown(box, { key: "Enter" });
    expect(captured.sendMessage).not.toHaveBeenCalled();
    fireEvent.click(stop);
    expect(captured.cancelStreamingTurn).toHaveBeenCalledTimes(1);
  });

  it("fills the box through the prefill ref", async () => {
    const prefill = { current: null as ((text: string) => void) | null };
    render(<MasteryComposer placeholder="Reply" prefillInputRef={prefill} />);
    act(() => prefill.current?.("a handed-off draft"));
    expect(screen.getByRole("textbox")).toHaveProperty(
      "value",
      "a handed-off draft",
    );
  });

  it("routes the text to the pinned review card instead of a chat turn", async () => {
    const onReviewAnswer = vi.fn(async () => true);
    render(
      <MasteryComposer
        placeholder="Reply"
        pinnedCard
        onReviewAnswer={onReviewAnswer}
      />,
    );
    const box = screen.getByRole("textbox");
    fireEvent.change(box, { target: { value: "my answer" } });
    fireEvent.keyDown(box, { key: "Enter" });
    expect(onReviewAnswer).toHaveBeenCalledWith("my answer");
    expect(captured.sendMessage).not.toHaveBeenCalled();
  });
});
