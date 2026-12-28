import { render } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { ChatMessageList } from "@/features/chat/messages/ChatMessageList";
import { initI18n } from "@/i18n/init";

initI18n("en");

const baseProps = {
  isStreaming: false,
  onCopyAssistantMessage: async () => undefined,
  showModeBadge: false,
};

const card = (id: string) => <div data-testid={`card-${id}`}>{id}</div>;

describe("mastery objective sections while streaming", () => {
  it("keeps a reply inside its section when the delayed lookup misses it", () => {
    const user = {
      id: 10,
      role: "user" as const,
      content: "Start",
      parentMessageId: null,
    };
    const reply = {
      id: 11,
      role: "assistant" as const,
      content: "First half",
      parentMessageId: 10,
    };
    const keys: Array<string | null | undefined> = ["kp1", undefined];

    const { container, rerender } = render(
      <ChatMessageList
        {...baseProps}
        messages={[user, reply]}
        objectiveKeyForMessage={(message) => keys[message.id === 10 ? 0 : 1]}
        renderObjectiveCard={card}
      />,
    );

    const section = container.querySelector(".objsec");
    expect(section).not.toBeNull();
    expect(section?.textContent).toContain("First half");
    expect(container.querySelectorAll(".objsec")).toHaveLength(1);
    expect(container.querySelectorAll('[data-testid="card-kp1"]')).toHaveLength(1);

    // Next streamed token: a new message object with the same id. The section
    // and the reply must stay mounted instead of being torn down and rebuilt.
    const nextReply = { ...reply, content: "First half and more" };
    keys[1] = "kp1";
    rerender(
      <ChatMessageList
        {...baseProps}
        messages={[user, nextReply]}
        objectiveKeyForMessage={(message) => keys[message.id === 10 ? 0 : 1]}
        renderObjectiveCard={card}
      />,
    );

    expect(container.querySelectorAll(".objsec")).toHaveLength(1);
    expect(container.querySelector(".objsec")).toBe(section);
    expect(container.querySelector(".objsec")?.textContent).toContain(
      "First half and more",
    );
  });

  it("still places a message outside when it explicitly belongs to no point", () => {
    const user = {
      id: 10,
      role: "user" as const,
      content: "Start",
      parentMessageId: null,
    };
    const reply = {
      id: 11,
      role: "assistant" as const,
      content: "Unsectioned reply",
      parentMessageId: 10,
    };
    const keys: Array<string | null | undefined> = ["kp1", null];

    const { container } = render(
      <ChatMessageList
        {...baseProps}
        messages={[user, reply]}
        objectiveKeyForMessage={(message) => keys[message.id === 10 ? 0 : 1]}
        renderObjectiveCard={card}
      />,
    );

    expect(container.querySelectorAll(".objsec")).toHaveLength(1);
    expect(container.querySelector(".objsec")?.textContent).not.toContain(
      "Unsectioned reply",
    );
    expect(container.textContent).toContain("Unsectioned reply");
  });
});
