"use client";

import { useEffect, useState } from "react";
import { Moon, Sun } from "lucide-react";
import { useTranslation } from "react-i18next";

import { useAppShell } from "@/context/AppShellContext";

/**
 * The mastery header's light/dark switch.
 *
 * The icon is chosen by the generated `.themebtn` CSS from the document's own
 * `.dark` class, so it paints the right glyph before hydration. The label and
 * action wait for the client theme state so the server markup and the first
 * client render agree.
 */
export function ThemeToggle() {
  const { t } = useTranslation();
  const { theme, setTheme } = useAppShell();
  const [mounted, setMounted] = useState(false);

  useEffect(() => {
    setMounted(true);
  }, []);

  const isDark = mounted && (theme === "dark" || theme === "glass");
  const label = isDark ? t("Switch to light theme") : t("Switch to dark theme");
  const title = isDark ? t("Light theme") : t("Dark theme");

  return (
    <button
      type="button"
      className="themebtn"
      aria-label={label}
      aria-pressed={isDark}
      title={title}
      onClick={() => setTheme(isDark ? "snow" : "dark")}
    >
      <Moon aria-hidden className="ic-moon size-4" />
      <Sun aria-hidden className="ic-sun size-4" />
    </button>
  );
}
