import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { ActivityFold } from "@/components/activity/ActivityFold";

describe("ActivityFold lazy mounting", () => {
  it("does not render children until first opened, then keeps them", () => {
    const { rerender } = render(
      <ActivityFold open={false}>
        <p>trace body</p>
      </ActivityFold>,
    );
    expect(screen.queryByText("trace body")).toBeNull();

    rerender(
      <ActivityFold open>
        <p>trace body</p>
      </ActivityFold>,
    );
    expect(screen.getByText("trace body")).toBeTruthy();

    // Closing again keeps the mounted content for the next open.
    rerender(
      <ActivityFold open={false}>
        <p>trace body</p>
      </ActivityFold>,
    );
    expect(screen.getByText("trace body")).toBeTruthy();
  });

  it("renders children immediately when first mounted open", () => {
    render(
      <ActivityFold open>
        <p>live trace</p>
      </ActivityFold>,
    );
    expect(screen.getByText("live trace")).toBeTruthy();
  });

  it("calls child render only through React nodes, not eagerly", () => {
    let built = 0;
    const Child = () => {
      built += 1;
      return <p>counted body</p>;
    };
    render(
      <ActivityFold open={false}>
        <Child />
      </ActivityFold>,
    );
    expect(built).toBe(0);
    fireEvent.click(document.createElement("button"));
    expect(built).toBe(0);
  });
});
