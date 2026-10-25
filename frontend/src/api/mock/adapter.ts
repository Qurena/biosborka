import { ApiError, type DigestApi } from "../client";
import type {
  ChatMessage,
  ChatResponse,
  IssueResponse,
  JobRef,
  Me,
  MlFollowupV1,
  NewsUserState,
  PostMessageRequest,
  Scenario,
  SubmitMessageResponse,
} from "../types";
import meFixture from "./fixtures/me.multi-company.json";
import ready from "./fixtures/issue.ready.U_57706.4of5.json";
import second from "./fixtures/issue.ready.U_8318.CFO.2of5.json";
import archive from "./fixtures/issue.archive.U_57706.2026-10-23.json";
import unsupported from "./fixtures/issue.no_supported_cards.U_57706.json";
import empty from "./fixtures/issue.no_candidates.U_57706.json";
import retrieval from "./fixtures/issue.retrieval_only.U_57706.json";

const STORAGE = "alfa-synthetic-mock-v1";
const copy = <T>(value: T): T => structuredClone(value);
type Pending = {
  ref: JobRef;
  issueId: string;
  chatId?: string;
  questionId?: string;
  readyAt: number;
};
type State = {
  userId: string | null;
  scenario: Scenario;
  issues: Record<string, IssueResponse>;
  chats: Record<string, ChatResponse>;
  jobs: Record<string, Pending>;
  states: Record<string, NewsUserState>;
  idem: Record<string, { body: string; result: unknown }>;
};
const initial = (): State => ({
  userId: null,
  scenario: "ready",
  issues: {},
  chats: {},
  jobs: {},
  states: {},
  idem: {},
});
function restore(): State {
  try {
    return (
      (JSON.parse(sessionStorage.getItem(STORAGE) || "null") as State) ||
      initial()
    );
  } catch {
    return initial();
  }
}
let state = restore();
const save = () => sessionStorage.setItem(STORAGE, JSON.stringify(state));
export function setMockScenario(scenario: Scenario) {
  state = { ...initial(), userId: state.userId, scenario };
  save();
}
export function resetMock() {
  state = initial();
  save();
}
export const getMockScenario = () => state.scenario;
const me = meFixture as Me;
const profiles = me.companies.map((company, index) => ({
  user_id:
    index === 0
      ? me.user.user_id
      : `00000000-0000-4000-8000-00000000080${index}`,
  display_name:
    index === 0
      ? "Елена Кравцова · синтетический профиль"
      : `Демопрофиль ${index + 1} · синтетический`,
  company_id: company.company_id,
  company_label: company.name + " · пример",
  recipient_role: company.recipient_role,
}));
const actor = () => {
  if (!state.userId) throw new ApiError("UNAUTHENTICATED", 401);
  return state.userId;
};
function currentMe(): Me {
  actor();
  const value = copy(me);
  if (state.userId !== me.user.user_id) {
    const profile = profiles.find((p) => p.user_id === state.userId)!;
    value.companies = value.companies.filter(
      (c) => c.company_id === profile.company_id,
    );
    value.user = {
      ...value.user,
      user_id: profile.user_id,
      full_name: profile.display_name,
    };
  }
  return value;
}
function company(id: string) {
  const value = currentMe().companies.find((c) => c.company_id === id);
  if (!value) throw new ApiError("NOT_FOUND", 404);
  return value;
}
function accessibleIssue(id: string) {
  actor();
  const issue = state.issues[id];
  if (!issue) throw new ApiError("NOT_FOUND", 404);
  const co = company(issue.issue.company_id);
  if (co.recipient_role !== issue.issue.recipient_role)
    throw new ApiError("NOT_FOUND", 404);
  return issue;
}
function chat(id: string) {
  const value = state.chats[id];
  if (!value) throw new ApiError("NOT_FOUND", 404);
  accessibleIssue(value.chat.issue_id);
  if (Date.parse(value.chat.expires_at) <= Date.parse(me.server_time))
    throw new ApiError("CHAT_EXPIRED", 410);
  value.chat.can_post = true;
  return value;
}
const jobRef = (status: JobRef["status"] = "succeeded"): JobRef => ({
  job_id: crypto.randomUUID(),
  status,
  error: null,
});
function addChat(issue: IssueResponse) {
  const meta = issue.issue.chat;
  if (!meta || state.chats[meta.chat_id]) return;
  state.chats[meta.chat_id] = {
    chat: { ...meta, issue_id: issue.issue.issue_id },
    jobs: [],
    messages: [
      {
        message_id: crypto.randomUUID(),
        role: "assistant",
        kind: "issue",
        news_id:
          issue.delivery?.items.find((item) => item.analysis)?.news_id || null,
        intent: null,
        text: null,
        created_at: meta.created_at,
      },
    ],
  };
}
function populate(companyId: string) {
  const co = company(companyId);
  const found = Object.values(state.issues).find(
    (i) => i.issue.company_id === companyId && i.issue.issue_date === me.today,
  );
  if (found) return found;
  const fixture = companyId === "U_8318" ? second : ready;
  const templates: Record<string, unknown> = {
    no_candidates: empty,
    no_supported_cards: unsupported,
    retrieval_only: retrieval,
  };
  const issue = copy((templates[state.scenario] || fixture) as IssueResponse);
  if (companyId !== issue.issue.company_id) {
    issue.issue.issue_id = crypto.randomUUID();
    if (issue.issue.chat) issue.issue.chat.chat_id = crypto.randomUUID();
  }
  issue.issue.company_id = companyId;
  issue.issue.recipient_role = co.recipient_role;
  if (issue.delivery) {
    issue.delivery.company_id = companyId;
    issue.delivery.recipient_role = co.recipient_role;
  }
  issue.issue.job = jobRef();
  state.issues[issue.issue.issue_id] = issue;
  addChat(issue);
  const old = copy(archive as IssueResponse);
  old.issue.issue_id = crypto.randomUUID();
  old.issue.company_id = companyId;
  old.issue.recipient_role = co.recipient_role;
  old.issue.job = jobRef();
  if (old.delivery) {
    old.delivery.company_id = companyId;
    old.delivery.recipient_role = co.recipient_role;
  }
  if (old.issue.chat) old.issue.chat.chat_id = crypto.randomUUID();
  state.issues[old.issue.issue_id] = old;
  addChat(old);
  if (["queued", "running", "failed"].includes(state.scenario)) {
    issue.delivery = null;
    issue.issue.chat = null;
    issue.issue.delivery_status = null;
    issue.issue.items_count = null;
    issue.issue.job = jobRef(state.scenario as JobRef["status"]);
    if (state.scenario === "failed")
      issue.issue.job.error = {
        code: "LLM_UNAVAILABLE",
        stage: "generation",
        retryable: true,
      };
    else
      state.jobs[issue.issue.job.job_id] = {
        ref: issue.issue.job,
        issueId: issue.issue.issue_id,
        readyAt: Date.now() + 3500,
      };
  }
  save();
  return issue;
}
function withStates(issue: IssueResponse) {
  const value = copy(issue);
  if (value.issue.chat)
    value.issue.chat.can_post =
      Date.parse(value.issue.chat.expires_at) > Date.parse(me.server_time);
  for (const item of value.delivery?.items || []) {
    const saved =
      state.states[`${actor()}:${value.issue.company_id}:${item.news_id}`];
    if (saved) value.user_state[item.news_id] = saved;
  }
  return value;
}
function idempotent<T>(
  operation: string,
  key: string,
  body: unknown,
  action: () => T,
): T {
  const scope = `${actor()}:${operation}:${key}`;
  const encoded = JSON.stringify(body);
  const old = state.idem[scope];
  if (old) {
    if (old.body !== encoded) throw new ApiError("IDEMPOTENCY_CONFLICT", 409);
    return copy(old.result as T);
  }
  const result = action();
  state.idem[scope] = { body: encoded, result };
  save();
  return copy(result);
}
function advance() {
  for (const pending of Object.values(state.jobs)) {
    if (pending.ref.status === "failed" || pending.ref.status === "succeeded")
      continue;
    if (Date.now() < pending.readyAt) {
      pending.ref.status = "running";
      continue;
    }
    const issue = accessibleIssue(pending.issueId);
    if (pending.chatId) {
      const value = chat(pending.chatId);
      const question = value.messages.find(
        (m) => m.message_id === pending.questionId,
      )!;
      const insufficient = /гарант|точн|insufficient/i.test(
        question.text || "",
      );
      const item =
        issue.delivery?.items.find(
          (i) => i.news_id === question.news_id && i.analysis,
        ) || issue.delivery?.items.find((i) => i.analysis);
      const followup: MlFollowupV1 = {
        schema_version: "ml.followup.v1",
        company_id: issue.issue.company_id,
        recipient_role: issue.issue.recipient_role,
        status: insufficient ? "insufficient_context" : "answered",
        answer: insufficient
          ? "В сохранённом выпуске нет данных для такого вывода. Проверьте условия конкретного договора и первоисточник."
          : "Сначала сопоставьте условия действующих договоров с изменением из новости. Оцените долю закупок, для которой это применимо, и проверьте ближайшие сроки пересмотра цены. Это синтетический ответ для проверки интерфейса.",
        citations:
          insufficient || !item?.analysis
            ? []
            : [
                {
                  news_id: item.news_id,
                  source_quote: item.analysis.source_quote,
                },
              ],
        ai_generated: true,
        bank_position: null,
        bank_position_status: "unavailable",
        disclaimer:
          issue.delivery?.disclaimer || "Синтетический пример ИИ-ответа.",
      };
      value.messages.push({
        message_id: crypto.randomUUID(),
        role: "assistant",
        kind: "followup",
        news_id: question.news_id,
        intent: question.intent,
        text: null,
        created_at: me.server_time,
        followup,
      });
    } else {
      const co = company(issue.issue.company_id);
      const generated = copy(
        (co.company_id === "U_8318" ? second : ready) as IssueResponse,
      );
      issue.delivery = generated.delivery;
      if (issue.delivery) {
        issue.delivery.company_id = co.company_id;
        issue.delivery.recipient_role = co.recipient_role;
      }
      issue.news_meta = generated.news_meta;
      issue.issue.delivery_status = "ready";
      issue.issue.items_count = issue.delivery?.items.length || 0;
      issue.issue.chat = {
        chat_id: crypto.randomUUID(),
        created_at: me.server_time,
        expires_at: "2026-10-27T18:12:00+03:00",
        can_post: true,
      };
      addChat(issue);
    }
    pending.ref.status = "succeeded";
    pending.ref.error = null;
    if (!pending.chatId) issue.issue.job = pending.ref;
  }
  save();
}
async function call<T>(fn: () => T, signal?: AbortSignal): Promise<T> {
  await new Promise<void>((resolve, reject) => {
    if (signal?.aborted) {
      reject(new DOMException("Aborted", "AbortError"));
      return;
    }
    const abort = () => {
      clearTimeout(timer);
      reject(new DOMException("Aborted", "AbortError"));
    };
    const timer = setTimeout(() => {
      signal?.removeEventListener("abort", abort);
      resolve();
    }, 60);
    signal?.addEventListener("abort", abort, { once: true });
  });
  return copy(fn());
}

export function createMockApi(): DigestApi {
  return {
    profiles: (signal) => call(() => ({ profiles }), signal),
    login: (userId) =>
      call(() => {
        if (!profiles.some((p) => p.user_id === userId))
          throw new ApiError("INVALID_DEMO_PROFILE", 403);
        if (state.userId !== userId)
          state = { ...initial(), scenario: state.scenario, userId };
        save();
      }),
    logout: () =>
      call(() => {
        state = initial();
        save();
      }),
    me: (signal) => call(currentMe, signal),
    ensureIssue: (id, key, signal) =>
      call(() => {
        idempotent(`prepare:${id}`, key, {}, () => populate(id).issue.issue_id);
        advance();
        return withStates(populate(id));
      }, signal),
    issues: (id, signal) =>
      call(() => {
        company(id);
        advance();
        return {
          company_id: id,
          window_hours: 72 as const,
          issues: Object.values(state.issues)
            .filter((i) => i.issue.company_id === id)
            .map((i) => withStates(i).issue)
            .sort((a, b) => b.issue_date.localeCompare(a.issue_date)),
        };
      }, signal),
    issue: (id, signal) =>
      call(() => {
        advance();
        return withStates(accessibleIssue(id));
      }, signal),
    retryIssue: (id, key) =>
      call(() => {
        const issue = accessibleIssue(id);
        idempotent(`retry:${id}`, key, {}, () => {
          if (!issue.issue.job.error?.retryable)
            throw new ApiError("RETRY_NOT_ALLOWED", 409);
          issue.issue.job.status = "queued";
          issue.issue.job.error = null;
          state.jobs[issue.issue.job.job_id] = {
            ref: issue.issue.job,
            issueId: id,
            readyAt: Date.now() + 2500,
          };
          return id;
        });
        return withStates(issue);
      }),
    messages: (id, signal) =>
      call(() => {
        advance();
        const value = chat(id);
        value.jobs = Object.values(state.jobs)
          .filter((j) => j.chatId === id)
          .map((j) => j.ref);
        return value;
      }, signal),
    post: (id, body: PostMessageRequest, key) =>
      call(() => {
        const value = chat(id);
        const issue = accessibleIssue(value.chat.issue_id);
        if (
          body.news_id &&
          !issue.delivery?.items.some(
            (i) => i.news_id === body.news_id && i.analysis,
          )
        )
          throw new ApiError("INVALID_INPUT", 422);
        if (body.kind === "card") {
          let message = value.messages.find(
            (m) =>
              ["issue", "card"].includes(m.kind) && m.news_id === body.news_id,
          );
          if (!message) {
            message = {
              message_id: crypto.randomUUID(),
              role: "assistant",
              kind: "card",
              news_id: body.news_id,
              intent: null,
              text: null,
              created_at: me.server_time,
            };
            value.messages.push(message);
          }
          save();
          return { messages: [message], job: null };
        }
        return idempotent<SubmitMessageResponse>(
          `question:${id}`,
          key,
          body,
          () => {
            if (!body.text.trim() || body.text.length > 4000)
              throw new ApiError("INVALID_INPUT", 422);
            if (
              Object.values(state.jobs).some(
                (j) =>
                  j.chatId === id &&
                  ["queued", "running"].includes(j.ref.status),
              )
            )
              throw new ApiError("FOLLOWUP_IN_PROGRESS", 409);
            const message: ChatMessage = {
              message_id: crypto.randomUUID(),
              role: "user",
              kind: "question",
              news_id: body.news_id,
              intent: body.intent,
              text: body.text,
              created_at: me.server_time,
            };
            const job = jobRef("queued");
            value.messages.push(message);
            state.jobs[job.job_id] = {
              ref: job,
              issueId: value.chat.issue_id,
              chatId: id,
              questionId: message.message_id,
              readyAt: Date.now() + 2300,
            };
            return { messages: [message], job };
          },
        );
      }),
    job: (id, signal) =>
      call(() => {
        actor();
        const pending = state.jobs[id];
        if (!pending) throw new ApiError("NOT_FOUND", 404);
        accessibleIssue(pending.issueId);
        if (pending.chatId) chat(pending.chatId);
        advance();
        const value = pending.chatId ? chat(pending.chatId) : null;
        return {
          ...pending.ref,
          messages:
            value?.messages.filter((m) => m.kind === "followup").slice(-1) ||
            [],
        };
      }, signal),
    retryJob: (id, key) =>
      call(() =>
        idempotent(`retry-job:${id}`, key, {}, () => {
          const pending = state.jobs[id];
          if (!pending?.chatId) throw new ApiError("NOT_FOUND", 404);
          chat(pending.chatId);
          if (!pending.ref.error?.retryable)
            throw new ApiError("RETRY_NOT_ALLOWED", 409);
          pending.ref.status = "queued";
          pending.ref.error = null;
          pending.readyAt = Date.now() + 2300;
          return pending.ref;
        }),
      ),
    newsState: (id, news, patch) =>
      call(() => {
        company(id);
        const key = `${actor()}:${id}:${news}`;
        const value = {
          ...(state.states[key] || {
            pinned: false,
            hidden: false,
            feedback: null,
          }),
          ...patch,
        };
        state.states[key] = value;
        save();
        return value;
      }),
    promos: (id, placement, issueId, signal) =>
      call(() => {
        company(id);
        accessibleIssue(issueId);
        return { placement, items: [] };
      }, signal),
  };
}
