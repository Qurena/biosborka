import { ApiError, type DigestApi } from "../client";
import type {
  ChatResponse,
  DemoProfile,
  IssueResponse,
  IssuesListResponse,
  JobRef,
  JobResponse,
  Me,
  NewsUserState,
  PromosResponse,
  SubmitMessageResponse,
} from "../types";
import { logRequest } from "../log";
import { routes } from "./routes";

export function createHttpApi(base: string): DigestApi {
  async function request<T>(
    method: string,
    path: string,
    body?: unknown,
    key?: string,
    signal?: AbortSignal,
  ): Promise<T> {
    let response: Response;
    try {
      response = await fetch(base.replace(/\/$/, "") + path, {
        method,
        credentials: "include",
        signal,
        headers: {
          ...(body !== undefined ? { "Content-Type": "application/json" } : {}),
          ...(key ? { "Idempotency-Key": key } : {}),
        },
        body: body !== undefined ? JSON.stringify(body) : undefined,
      });
    } catch (error) {
      if (error instanceof DOMException && error.name === "AbortError")
        throw error;
      throw new ApiError("NETWORK_ERROR");
    }
    logRequest(method, path, response.status);
    if (!response.ok) {
      const value: unknown = await response.json().catch(() => null);
      const code =
        value &&
        typeof value === "object" &&
        "code" in value &&
        typeof value.code === "string"
          ? value.code
          : `HTTP_${response.status}`;
      throw new ApiError(code, response.status);
    }
    return response.status === 204
      ? (undefined as T)
      : ((await response.json()) as T);
  }
  return {
    profiles: (signal) =>
      request<{ profiles: DemoProfile[] }>(
        "GET",
        routes.profiles,
        undefined,
        undefined,
        signal,
      ),
    login: async (userId) => {
      await request("POST", routes.login, { user_id: userId });
    },
    logout: () => request<void>("POST", routes.logout),
    me: (signal) => request<Me>("GET", routes.me, undefined, undefined, signal),
    ensureIssue: (company, key, signal) =>
      request<IssueResponse>("POST", routes.issues(company), {}, key, signal),
    issues: (company, signal) =>
      request<IssuesListResponse>(
        "GET",
        routes.issues(company) + "?window_hours=72",
        undefined,
        undefined,
        signal,
      ),
    issue: (issue, signal) =>
      request<IssueResponse>(
        "GET",
        routes.issue(issue),
        undefined,
        undefined,
        signal,
      ),
    retryIssue: (issue, key) =>
      request<IssueResponse>("POST", routes.retryIssue(issue), {}, key),
    messages: (chat, signal) =>
      request<ChatResponse>(
        "GET",
        routes.messages(chat),
        undefined,
        undefined,
        signal,
      ),
    post: (chat, body, key) =>
      request<SubmitMessageResponse>("POST", routes.messages(chat), body, key),
    job: (job, signal) =>
      request<JobResponse>(
        "GET",
        routes.job(job),
        undefined,
        undefined,
        signal,
      ),
    retryJob: (job, key) =>
      request<JobRef>("POST", routes.retryJob(job), {}, key),
    newsState: (company, news, patch) =>
      request<NewsUserState>("PATCH", routes.newsState(company, news), patch),
    promos: (company, placement, issue, signal) =>
      request<PromosResponse>(
        "GET",
        routes.promos(company, placement, issue),
        undefined,
        undefined,
        signal,
      ),
  };
}
