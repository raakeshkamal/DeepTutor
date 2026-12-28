import { useEffect } from "react";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import {
  ChatStateAdapterProvider,
  useChatStateAdapter,
} from "@/features/chat/ChatStateAdapter";
import { ChatMessageList } from "@/features/chat/messages/ChatMessageList";
import { messageUsage } from "@/features/chat/messages/usage-summary";
import { initI18n } from "@/i18n/init";

initI18n("en");

const fixtures = vi.hoisted(() => ({
  usage: {
    total_tokens: 26050,
    prompt_tokens: 20000,
    completion_tokens: 6050,
    cache_read_input_tokens: 6500,
    cache_creation_input_tokens: 0,
    cache_input_tokens: 20000,
    cache_reported_calls: 1,
    cache_hit_rate: 0.325,
    total_calls: 2,
  },
}));

const transport = vi.hoisted(() => {
  type MockEvent = Record<string, unknown>;
  type EventListener = (event: MockEvent) => void;
  const instances: MockUnifiedTurnClient[] = [];

  class MockUnifiedTurnClient {
    connected = false;
    submitted: Array<Record<string, unknown>> = [];

    constructor(
      private readonly onEvent: EventListener,
      private readonly onClose?: () => void,
    ) {
      instances.push(this);
    }

    connect(): void {
      this.connected = true;
    }

    setResumeState(): void {}

    disconnect(): void {
      this.connected = false;
      this.onClose?.();
    }

    send(message: Record<string, unknown>): void {
      if (message.type !== "start_turn") return;
      const turnId = "turn-live-usage";
      const sessionId = "session-live-usage";
      const stamp = () => Date.now() / 1000;
      window.setTimeout(() => {
        this.onEvent({
          type: "session",
          source: "turn_runtime",
          stage: "",
          content: "",
          metadata: { session_id: sessionId, turn_id: turnId },
          session_id: sessionId,
          turn_id: turnId,
          seq: 1,
          timestamp: stamp(),
        });
      }, 0);
      window.setTimeout(() => {
        this.onEvent({
          type: "content",
          source: "mastery_path",
          stage: "responding",
          content: "Answer text.",
          metadata: {},
          session_id: sessionId,
          turn_id: turnId,
          seq: 2,
          timestamp: stamp(),
        });
      }, 0);
      window.setTimeout(() => {
        this.onEvent({
          type: "done",
          source: "mastery_path",
          stage: "",
          content: "",
          metadata: {
            status: "completed",
            usage_summary: fixtures.usage,
            user_message_id: 2,
            assistant_message_id: 3,
          },
          session_id: sessionId,
          turn_id: turnId,
          seq: 3,
          timestamp: stamp(),
        });
      }, 0);
    }

    sendAwaitingAck(): Promise<boolean> {
      return Promise.resolve(true);
    }
  }

  return { MockUnifiedTurnClient, instances };
});

vi.mock("@/features/chat/transport/UnifiedTurnClient", () => ({
  UnifiedTurnClient: transport.MockUnifiedTurnClient,
}));

function Harness() {
  const chat = useChatStateAdapter();

  useEffect(() => {
    chat.newSession();
    // Only initialize the draft once; the provider owns subsequent state.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const last = chat.state.messages.at(-1);
  const stored = messageUsage(
    last?.role === "assistant" ? last.events : undefined,
  );

  return (
    <div>
      <span data-testid="streaming">{String(chat.state.isStreaming)}</span>
      <span data-testid="event-types">
        {(last?.events ?? []).map((event) => event.type).join(",")}
      </span>
      <span data-testid="usage-total">{stored?.total_tokens ?? "none"}</span>
      <button type="button" onClick={() => chat.sendMessage("hello")}>
        Start turn
      </button>
      <ChatMessageList
        messages={chat.state.messages}
        isStreaming={chat.state.isStreaming}
        sessionId={chat.state.sessionId}
        onCopyAssistantMessage={async () => undefined}
      />
    </div>
  );
}

describe("live usage footer", () => {
  it("keeps the done frame's usage summary on the reply so the footer renders when the stream ends", async () => {
    const user = userEvent.setup();
    render(
      <ChatStateAdapterProvider>
        <Harness />
      </ChatStateAdapterProvider>,
    );

    await user.click(screen.getByRole("button", { name: "Start turn" }));
    await waitFor(() =>
      expect(screen.getByTestId("streaming")).toHaveTextContent("false"),
    );

    expect(screen.getByTestId("event-types").textContent).toContain("done");
    expect(screen.getByTestId("usage-total")).toHaveTextContent("26050");
    expect(
      await screen.findByRole("button", {
        name: /26\.1K tokens, Cache hit rate 32\.5%/,
      }),
    ).toBeInTheDocument();
  });
});
