// Interface language: one typed dictionary per language (en.ts is the reference shape),
// a tiny store persisted in localStorage, and locale-aware number and month formatting.
// React components read text with useT(); plain modules (connector, canvas loop) call t().
import { useSyncExternalStore } from "react";
import { en, type Messages } from "./en";
import { it } from "./it";
import { de } from "./de";
import { fr } from "./fr";

export type Lang = "it" | "en" | "de" | "fr";
export type { Messages };

export const LANGUAGES: { id: Lang; short: string; name: string }[] = [
  { id: "it", short: "IT", name: "Italiano" },
  { id: "en", short: "EN", name: "English" },
  { id: "de", short: "DE", name: "Deutsch" },
  { id: "fr", short: "FR", name: "Français" },
];

const DICT: Record<Lang, Messages> = { it, en, de, fr };
const LOCALE: Record<Lang, string> = { it: "it-CH", en: "en-CH", de: "de-CH", fr: "fr-CH" };
const STORAGE_KEY = "forkcast.lang";

const isLang = (v: unknown): v is Lang => typeof v === "string" && v in DICT;

function initialLang(): Lang {
  try {
    const saved = localStorage.getItem(STORAGE_KEY);
    if (isLang(saved)) return saved;
  } catch { /* storage blocked: fall through to the browser language */ }
  for (const tag of typeof navigator === "undefined" ? [] : navigator.languages ?? [navigator.language]) {
    const base = tag.slice(0, 2).toLowerCase();
    if (isLang(base)) return base;
  }
  return "en";
}

let current: Lang = initialLang();
const listeners = new Set<() => void>();
if (typeof document !== "undefined") document.documentElement.lang = current;

export const getLang = (): Lang => current;
export const t = (): Messages => DICT[current];
export const locale = (): string => LOCALE[current];
/** The language the backend answers in: the AI writes in all four; sentences the engine writes itself
 *  exist in English and Italian, so German and French read English there. */
export const backendLang = (): Lang => current;

export function setLang(lang: Lang): void {
  if (lang === current) return;
  current = lang;
  document.documentElement.lang = lang;
  try { localStorage.setItem(STORAGE_KEY, lang); } catch { /* not persisted, still applied */ }
  listeners.forEach((fn) => fn());
}

function subscribe(fn: () => void) {
  listeners.add(fn);
  return () => { listeners.delete(fn); };
}

export const useLang = (): Lang => useSyncExternalStore(subscribe, getLang);
export const useT = (): Messages => DICT[useLang()];

interface NumberFormatter { format(value: number): string }
const formats = new Map<string, NumberFormatter>();
/** Cached number formatter for the current language. fr-CH groups digits with a narrow
 *  no-break space (U+202F) that almost vanishes in Inter, so it becomes a regular one. */
export function numberFormat(options: Intl.NumberFormatOptions = {}): NumberFormatter {
  const key = current + JSON.stringify(options);
  let f = formats.get(key);
  if (!f) {
    const intl = new Intl.NumberFormat(LOCALE[current], options);
    f = { format: (value) => intl.format(value).replace(/\u202f/g, "\u00a0") };
    formats.set(key, f);
  }
  return f;
}

const months = new Map<Lang, string[]>();
/** Short month name (0 = January) in the current language, e.g. "Jan", "gen", "Jan.", "janv.". */
export function monthShort(index: number): string {
  let names = months.get(current);
  if (!names) {
    const f = new Intl.DateTimeFormat(LOCALE[current], { month: "short", timeZone: "UTC" });
    names = Array.from({ length: 12 }, (_, i) => f.format(Date.UTC(2000, i, 1)));
    months.set(current, names);
  }
  return names[((index % 12) + 12) % 12];
}
