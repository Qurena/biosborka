export type RecipientRole = "CEO" | "CFO" | "OWNER";
export type DeliveryStatus =
  | "ready"
  | "no_supported_cards"
  | "no_candidates"
  | "retrieval_only";
export type Scenario = DeliveryStatus | "queued" | "running" | "failed";
export interface Analysis {
  source_quote: string;
  why_relevant: string;
  risks: string[];
  opportunities: string[];
  checks: string[];
}
export interface DeliveryItem {
  news_id: string;
  rank: number;
  title: string;
  source: string;
  url: string;
  published_at: string;
  analysis: Analysis | null;
}
export interface MlDeliveryV1 {
  schema_version: "ml.delivery.v1";
  company_id: string;
  recipient_role: RecipientRole;
  generated_at: string;
  status: DeliveryStatus;
  items: DeliveryItem[];
  ai_generated: boolean;
  bank_position: null;
  bank_position_status: "unavailable";
  disclaimer: string;
}
export interface MlFollowupV1 {
  schema_version: "ml.followup.v1";
  company_id: string;
  recipient_role: RecipientRole;
  status: "answered" | "insufficient_context";
  answer: string;
  citations: { news_id: string; source_quote: string }[];
  ai_generated: true;
  bank_position: null;
  bank_position_status: "unavailable";
  disclaimer: string;
}
export interface DemoProfile {
  user_id: string;
  display_name: string;
  company_id: string;
  company_label: string;
  recipient_role: RecipientRole;
}
export interface CompanyAccess {
  company_id: string;
  name: string;
  short_name: string;
  industry: string;
  initials: string;
  recipient_role: RecipientRole;
}
export interface Me {
  user: {
    user_id: string;
    full_name: string;
    initials: string;
    position: string;
  };
  today: string;
  server_time: string;
  companies: CompanyAccess[];
}
export interface SafeJobError {
  code: string;
  stage: string;
  retryable: boolean;
}
export interface JobRef {
  job_id: string;
  status: "queued" | "running" | "succeeded" | "failed";
  error: SafeJobError | null;
}
export interface ChatMeta {
  chat_id: string;
  created_at: string;
  expires_at: string;
  can_post: boolean;
}
export interface IssueMeta {
  issue_id: string;
  company_id: string;
  issue_date: string;
  recipient_role: RecipientRole;
  job: JobRef;
  delivery_status: DeliveryStatus | null;
  items_count: number | null;
  chat: ChatMeta | null;
}
export interface NewsMeta {
  importance: number | null;
  lead: string | null;
  tags: string[];
}
export type FeedbackValue =
  | "Полезно"
  | "Не про мой бизнес"
  | "Неточный разбор"
  | "Уже знал(а)";
export interface NewsUserState {
  pinned: boolean;
  hidden: boolean;
  feedback: FeedbackValue | null;
  updated_at?: string;
}
export interface IssueResponse {
  issue: IssueMeta;
  delivery: MlDeliveryV1 | null;
  news_meta: Record<string, NewsMeta>;
  user_state: Record<string, NewsUserState>;
}
export interface IssuesListResponse {
  company_id: string;
  window_hours: 72;
  issues: IssueMeta[];
}
export type ChipIntent = "why" | "todo" | "source";
export interface ChatMessage {
  message_id: string;
  job_id?: string | null;
  role: "user" | "assistant";
  kind: "issue" | "card" | "question" | "followup";
  news_id: string | null;
  intent: ChipIntent | null;
  text: string | null;
  created_at: string;
  followup?: MlFollowupV1;
}
export interface ChatResponse {
  chat: ChatMeta & { issue_id: string };
  messages: ChatMessage[];
  jobs: JobRef[];
}
export type PostMessageRequest =
  | { kind: "card"; news_id: string }
  | {
      kind: "question";
      text: string;
      news_id: string | null;
      intent: ChipIntent | null;
    };
export interface SubmitMessageResponse {
  messages: ChatMessage[];
  job: JobRef | null;
}
export interface JobResponse extends JobRef {
  messages: ChatMessage[];
}
export interface Promo {
  promo_id: string;
  title: string;
  body: string;
  testing_only: true;
}
export interface PromosResponse {
  placement: "feed" | "chat_sidebar";
  items: Promo[];
}
