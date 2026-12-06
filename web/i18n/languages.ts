/** UI locales that have a selectable bundle. The bundles may fall back to English per key. */
export const APP_LANGUAGES = [{ code: "en", labelKey: "language.english" }] as const;

export type AppLanguage = (typeof APP_LANGUAGES)[number]["code"];

const SUPPORTED_CODES: ReadonlySet<string> = new Set(
  APP_LANGUAGES.map(({ code }) => code),
);

export function isAppLanguage(value: unknown): value is AppLanguage {
  return typeof value === "string" && SUPPORTED_CODES.has(value);
}

export function normalizeLanguage(value: unknown): AppLanguage {
  // One UI locale ships. A stored code from another deployment reads as English.
  if (typeof value !== "string") return "en";
  void value;
  return "en";
}

/** Model output can use more languages than the app UI locale supports. */
export type ResponseLanguage = "en";
