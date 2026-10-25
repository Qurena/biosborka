import type { DeliveryItem, IssueResponse, NewsUserState } from "../api/types";
export const roleNames = {
  CEO: "генеральный директор",
  CFO: "финансовый директор",
  OWNER: "собственник",
};
export const clockTime = (value: string) =>
  new Intl.DateTimeFormat("ru-RU", {
    timeZone: "Europe/Moscow",
    hour: "2-digit",
    minute: "2-digit",
  }).format(new Date(value));
export const dayLabel = (value: string) =>
  new Intl.DateTimeFormat("ru-RU", {
    timeZone: "Europe/Moscow",
    day: "numeric",
    month: "long",
  }).format(new Date(value.length === 10 ? value + "T12:00:00+03:00" : value));
export const fullDate = (value: string) =>
  new Intl.DateTimeFormat("ru-RU", {
    timeZone: "Europe/Moscow",
    weekday: "long",
    day: "numeric",
    month: "long",
  }).format(new Date(value));
export const remainingHours = (expires: string, now: string) =>
  Math.max(0, Math.ceil((Date.parse(expires) - Date.parse(now)) / 3_600_000));
export const safeUrl = (url: string): string | null => {
  try {
    const parsed = new URL(url);
    return ["http:", "https:"].includes(parsed.protocol) &&
      !parsed.username &&
      !parsed.password
      ? parsed.href
      : null;
  } catch {
    return null;
  }
};
export const defaultState: NewsUserState = {
  pinned: false,
  hidden: false,
  feedback: null,
};
export function partitionNews(issue: IssueResponse) {
  const items = issue.delivery?.items || [];
  const visible = items.filter(
    (item) => !issue.user_state[item.news_id]?.hidden,
  );
  const analyzed = visible.filter((item) => item.analysis !== null);
  return {
    analyzed,
    sources: visible.filter((item) => item.analysis === null),
    primary: analyzed[0],
    hidden: items.filter((item) => issue.user_state[item.news_id]?.hidden),
  };
}
export function summaryNews(issues: IssueResponse[]) {
  const seen = new Set<string>();
  const result: { item: DeliveryItem; date: string; issueId: string }[] = [];
  for (const issue of [...issues].sort((a, b) =>
    b.issue.issue_date.localeCompare(a.issue.issue_date),
  )) {
    for (const item of [...(issue.delivery?.items || [])].sort(
      (a, b) => a.rank - b.rank,
    )) {
      if (seen.has(item.news_id) || issue.user_state[item.news_id]?.hidden)
        continue;
      seen.add(item.news_id);
      result.push({
        item,
        date: issue.issue.issue_date,
        issueId: issue.issue.issue_id,
      });
    }
  }
  return result;
}
export function issueState(issue: IssueResponse) {
  return issue.issue.job.status === "succeeded"
    ? issue.delivery?.status || "no_candidates"
    : issue.issue.job.status;
}
export function errorText(error: unknown) {
  const code =
    error && typeof error === "object" && "code" in error
      ? String(error.code)
      : "UNKNOWN_ERROR";
  const messages: Record<string, string> = {
    NETWORK_ERROR: "Не удалось связаться с сервером. Проверьте подключение.",
    UNAUTHENTICATED: "Сессия завершена. Выберите демопрофиль снова.",
    CHAT_EXPIRED: "Срок хранения чата истёк.",
    CHAT_READ_ONLY: "Этот чат недоступен для отправки сообщений.",
    FOLLOWUP_IN_PROGRESS: "Дождитесь ответа на предыдущий вопрос.",
    INDEX_NOT_READY: "Поисковый индекс ещё не подготовлен.",
    LLM_UNAVAILABLE: "Сервис аналитики временно недоступен.",
    LLM_NOT_CONFIGURED:
      "Сервис аналитики не настроен. После настройки администратором повторите подготовку.",
    MODEL_OUTPUT_INVALID:
      "Не удалось подготовить корректный ответ по источникам.",
    ML_STAGE_FAILED:
      "Не удалось подготовить ответ. Можно отправить новый вопрос.",
    WORKER_OUTCOME_UNKNOWN:
      "Результат задания неизвестен. Требуется проверка оператора.",
    HTTP_503: "База данных временно недоступна.",
    DATABASE_UNAVAILABLE: "База данных временно недоступна.",
  };
  return messages[code] || `Не удалось выполнить запрос (${code}).`;
}
