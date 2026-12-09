/// <reference path="./react-syntax-highlighter-prism-themes.d.ts" />

import type { CSSProperties } from "react";

type PrismTheme = {
  [key: string]: CSSProperties;
};

// One kept theme (LEAR-149): the other 46 Prism styles left with the full
// grammar set. Saved theme ids fall back to oneDark in getCodeBlockTheme.
import oneDark from "react-syntax-highlighter/dist/esm/styles/prism/one-dark";

/** Stable theme id. Only one theme ships now. */
export type CodeBlockThemeId = "oneDark";

/** A single Prism theme option with display label and the style object. */
export interface CodeBlockThemeOption {
  /** Stable camelCase ID used for storage and lookup. */
  id: CodeBlockThemeId;
  /** Human-readable label (e.g., "One Dark"). */
  label: string;
  /** The Prism style object for syntax highlighting. */
  style: PrismTheme;
}

/** The one installed Prism theme. */
export const CODE_BLOCK_THEME_OPTIONS: readonly CodeBlockThemeOption[] = [
  { id: "oneDark", label: "One Dark", style: oneDark },
];

/** Get a Prism theme style by ID, falling back to oneDark for invalid IDs. */
export function getCodeBlockTheme(id: string): PrismTheme {
  const option = CODE_BLOCK_THEME_OPTIONS.find((opt) => opt.id === id);
  return option?.style ?? oneDark;
}

/** Extract the background color from a Prism style object.
 *
 * Returns the background color if available, or undefined if not.
 * This is used for theme-derived background styling.
 */
export function getCodeBlockThemeBackground(
  style: PrismTheme,
): string | undefined {
  const preStyle = style['pre[class*="language-"]'];
  if (preStyle && typeof preStyle === "object") {
    const backgroundColor = preStyle.backgroundColor;
    if (typeof backgroundColor === "string") {
      return backgroundColor;
    }
    const background = preStyle.background;
    if (typeof background === "string") {
      return background;
    }
  }
  return undefined;
}
