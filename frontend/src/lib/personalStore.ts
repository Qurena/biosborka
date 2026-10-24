import { useSyncExternalStore } from "react";
import type { CompanyAccess, DeliveryItem, NewsMeta } from "../api/types";
import { config } from "../config";

export interface SavedNews {
  userId: string;
  company: CompanyAccess;
  item: DeliveryItem;
  meta?: NewsMeta;
  savedAt: string;
}
export interface NewsFeedback {
  value: "useful" | "useless";
  reason: string;
  comment: string;
  updatedAt: string;
}
interface PersonalData {
  saved: Record<string, SavedNews>;
  feedback: Record<string, NewsFeedback>;
  subscriptions: Record<string, boolean>;
}
const storageKey = `alfa-business-personal-library-v1:${config.mode}`;
const empty = (): PersonalData => ({
  saved: {},
  feedback: {},
  subscriptions: {},
});
function read(): PersonalData {
  try {
    const raw = JSON.parse(localStorage.getItem(storageKey) || "null");
    return raw && raw.saved && raw.feedback && raw.subscriptions
      ? raw
      : empty();
  } catch {
    return empty();
  }
}
let snapshot = read();
const listeners = new Set<() => void>();
window.addEventListener("storage", (event) => {
  if (event.key === storageKey || event.key === null) {
    snapshot = read();
    listeners.forEach((fn) => fn());
  }
});
function subscribe(fn: () => void) {
  listeners.add(fn);
  return () => {
    listeners.delete(fn);
  };
}
export function usePersonalData() {
  return useSyncExternalStore(subscribe, () => snapshot);
}
export const newsKey = (user: string, company: string, news: string) =>
  `${user}:${company}:${news}`;
export const sourceKey = (user: string, source: string) => `${user}:${source}`;
function commit(next: PersonalData) {
  // Persist before reporting success: quota or storage errors must be visible.
  try {
    localStorage.setItem(storageKey, JSON.stringify(next));
  } catch {
    throw new Error(
      "Браузер не разрешил сохранение. Разрешите локальное хранилище и повторите.",
    );
  }
  snapshot = next;
  listeners.forEach((fn) => fn());
}
export function saveNews(entry: SavedNews) {
  const key = newsKey(
    entry.userId,
    entry.company.company_id,
    entry.item.news_id,
  );
  commit({
    ...snapshot,
    saved: { ...snapshot.saved, [key]: structuredClone(entry) },
  });
}
export function removeSaved(key: string) {
  const saved = { ...snapshot.saved };
  delete saved[key];
  commit({ ...snapshot, saved });
}
export function setFeedback(key: string, value: NewsFeedback) {
  commit({ ...snapshot, feedback: { ...snapshot.feedback, [key]: value } });
}
export function setSubscription(user: string, source: string, active: boolean) {
  commit({
    ...snapshot,
    subscriptions: {
      ...snapshot.subscriptions,
      [sourceKey(user, source)]: active,
    },
  });
}
