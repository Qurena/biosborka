import type {
  ChatResponse,
  DemoProfile,
  IssueResponse,
  IssuesListResponse,
  JobRef,
  JobResponse,
  Me,
  NewsUserState,
  PostMessageRequest,
  PromosResponse,
  SubmitMessageResponse,
} from "./types";

export class ApiError extends Error {
  constructor(
    public code: string,
    public status = 0,
  ) {
    super(code);
  }
}
export interface DigestApi {
  profiles(signal?: AbortSignal): Promise<{ profiles: DemoProfile[] }>;
  login(userId: string): Promise<void>;
  logout(): Promise<void>;
  me(signal?: AbortSignal): Promise<Me>;
  ensureIssue(
    companyId: string,
    key: string,
    signal?: AbortSignal,
  ): Promise<IssueResponse>;
  issues(companyId: string, signal?: AbortSignal): Promise<IssuesListResponse>;
  issue(issueId: string, signal?: AbortSignal): Promise<IssueResponse>;
  retryIssue(issueId: string, key: string): Promise<IssueResponse>;
  messages(chatId: string, signal?: AbortSignal): Promise<ChatResponse>;
  post(
    chatId: string,
    body: PostMessageRequest,
    key: string,
  ): Promise<SubmitMessageResponse>;
  job(jobId: string, signal?: AbortSignal): Promise<JobResponse>;
  retryJob(jobId: string, key: string): Promise<JobRef>;
  newsState(
    companyId: string,
    newsId: string,
    patch: Partial<NewsUserState>,
  ): Promise<NewsUserState>;
  promos(
    companyId: string,
    placement: "feed" | "chat_sidebar",
    issueId: string,
    signal?: AbortSignal,
  ): Promise<PromosResponse>;
}
