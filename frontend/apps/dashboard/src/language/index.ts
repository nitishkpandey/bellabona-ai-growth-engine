// English or German. The server reads the same cookie: backend/crm/language.py. Changing the
// language only changes what is shown. No page is left and nothing that was typed is lost.
import { useSyncExternalStore } from "react";

import { german } from "./german";

export type Language = "en" | "de";
/** Every text of the dashboard. A text without German wording does not compile. */
export type Text = keyof typeof german;

const listeners = new Set<() => void>();
// The server wrote the language of the cookie into the page.
let language: Language = document.documentElement.lang === "de" ? "de" : "en";

function show(next: Language) {
  if (next === language) return;
  language = next;
  document.documentElement.lang = next;
  listeners.forEach((listener) => listener());
}

export function choose(next: Language) {
  const secure = window.location.protocol === "https:" ? "; secure" : "";
  document.cookie = `lang=${next}; path=/; max-age=31536000; samesite=lax${secure}`;
  show(next);
}

/** Another tab may have changed it. */
function follow() {
  const kept = /(?:^|; )lang=(en|de)(?:;|$)/.exec(document.cookie)?.[1];
  if (!document.hidden && kept) show(kept as Language);
}
document.addEventListener("visibilitychange", follow);
window.addEventListener("pageshow", follow);

function subscribe(listener: () => void) {
  listeners.add(listener);
  return () => void listeners.delete(listener);
}

export const current = () => language;
export const useLanguage = () => useSyncExternalStore(subscribe, current);

/** The text in the chosen language. "{name}" is replaced by the value of that name. */
export function t(text: Text, values: Record<string, string | number | null> = {}): string {
  const wording: string = language === "de" ? german[text] : text;
  return wording.replace(/\{(\w+)\}/g, (_, name: string) => String(values[name] ?? ""));
}

const locale = () => (language === "de" ? "de-DE" : "en-GB");
const ZONE = "Europe/Berlin";

export const savedAt = (time: string) =>
  new Intl.DateTimeFormat(locale(), {
    dateStyle: "long",
    timeStyle: "short",
    timeZone: ZONE,
  }).format(new Date(time));

/** For a date without a time, such as 2026-12-29. */
export const day = (date: string) =>
  new Intl.DateTimeFormat(locale(), { dateStyle: "long", timeZone: "UTC" }).format(new Date(date));

export const clock = (time: Date | null) => time?.toLocaleTimeString(locale()) ?? "";
export const number = (value: number) => value.toLocaleString(locale());
