import { fireEvent, render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { initI18n } from "@/i18n/init";

const themeState = vi.hoisted(() => ({
  theme: "snow" as "light" | "dark" | "glass" | "snow",
  setTheme: vi.fn(),
}));

vi.mock("@/context/AppShellContext", () => ({
  useAppShell: () => ({
    theme: themeState.theme,
    setTheme: themeState.setTheme,
  }),
}));

const { ThemeToggle } = await import("@/components/space/learning/ThemeToggle");

initI18n("en");

describe("ThemeToggle", () => {
  beforeEach(() => {
    themeState.theme = "snow";
  });

  it("turns a light preference into the dark theme", async () => {
    render(<ThemeToggle />);
    const button = await screen.findByRole("button", {
      name: "Switch to dark theme",
    });
    expect(button).toHaveAttribute("aria-pressed", "false");
    fireEvent.click(button);
    expect(themeState.setTheme).toHaveBeenCalledWith("dark");
  });

  it("turns a dark preference back into the light theme", async () => {
    themeState.theme = "dark";
    render(<ThemeToggle />);
    const button = await screen.findByRole("button", {
      name: "Switch to light theme",
    });
    expect(button).toHaveAttribute("aria-pressed", "true");
    fireEvent.click(button);
    expect(themeState.setTheme).toHaveBeenCalledWith("snow");
  });
});
