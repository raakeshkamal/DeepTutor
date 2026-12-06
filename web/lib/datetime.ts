import type { AppLanguage } from "@/i18n/languages";

export type Language = AppLanguage;

export function getLocale(lang: Language): string {
  void lang;
  return "en-US";
}

export function formatDate(
  date: Date,
  lang: Language,
  options: Intl.DateTimeFormatOptions = {
    year: "numeric",
    month: "short",
    day: "numeric",
  },
): string {
  return new Intl.DateTimeFormat(getLocale(lang), options).format(date);
}
