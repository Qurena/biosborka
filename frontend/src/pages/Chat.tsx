import { AlfaMark } from "../components/AlfaMark";
import { NewsTools } from "../components/NewsTools";
import { DemoPromo } from "../components/DemoPromo";
import { useEffect, useRef, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useNavigate, useParams, useSearchParams } from "react-router-dom";
import { api } from "../api";
import type {
  ChatResponse,
  ChipIntent,
  JobRef,
  PostMessageRequest,
} from "../api/types";
import { useIssue, useScope } from "../hooks";
import { useSession } from "../Session";
import { clockTime, dayLabel, errorText, remainingHours } from "../lib/format";
import { companyPath, useCompany } from "../components/Shell";
import { Analysis, Followup } from "../components/Analysis";
import { ErrorState, Loading, useToast } from "../components/Shared";
import { Icon } from "../components/Icon";

function JobWatcher({
  job,
  scope,
  chatId,
}: {
  job: JobRef;
  scope: readonly string[];
  chatId: string;
}) {
  const client = useQueryClient();
  const query = useQuery({
    queryKey: [...scope, "chat", chatId, "job", job.job_id],
    queryFn: ({ signal }) => api.job(job.job_id, signal),
    retry: false,
    refetchInterval: (q) =>
      !q.state.error &&
      (!q.state.data || ["queued", "running"].includes(q.state.data.status))
        ? 800
        : false,
  });
  const terminal =
    query.data && ["succeeded", "failed"].includes(query.data.status);
  useEffect(() => {
    if (terminal || query.error)
      void client.invalidateQueries({
        queryKey: [...scope, "chat", chatId, "messages"],
      });
  }, [terminal, query.error, client, scope, chatId]);
  return null;
}

function FailedReply({
  job,
  canRetry,
  busy,
  onRetry,
}: {
  job: JobRef;
  canRetry: boolean;
  busy: boolean;
  onRetry: (id: string) => void;
}) {
  return (
    <div className="state err" role="alert">
      <div>
        <h2>Ответ не получен</h2>
        <p>{errorText({ code: job.error?.code })}</p>
        {canRetry && job.error?.retryable && (
          <button
            className="btn btn-secondary btn-sm"
            disabled={busy}
            onClick={() => onRetry(job.job_id)}
          >
            Повторить ответ
          </button>
        )}
      </div>
    </div>
  );
}
export function Chat() {
  const company = useCompany();
  const { issueId = "" } = useParams();
  const issue = useIssue(company, issueId);
  if (issue.isPending)
    return (
      <main className="d-main">
        <Loading title="Открываем чат выпуска…" />
      </main>
    );
  if (issue.error)
    return (
      <main className="d-main">
        <ErrorState error={issue.error} />
      </main>
    );
  if (!issue.data.issue.chat)
    return (
      <main className="d-main">
        <div className="state">
          <div>
            <h1>Чат недоступен</h1>
            <p>Чат создаётся только для выпуска с готовым разбором.</p>
          </div>
        </div>
      </main>
    );
  return (
    <ChatContent
      key={issue.data.issue.chat.chat_id}
      issueId={issueId}
      chatId={issue.data.issue.chat.chat_id}
    />
  );
}
function ChatContent({ issueId, chatId }: { issueId: string; chatId: string }) {
  const company = useCompany();
  const me = useSession();
  const scope = useScope(company);
  const stableScope = scope.join(":");
  const memoScope = useRef<readonly string[]>(scope);
  if (memoScope.current.join(":") !== stableScope) memoScope.current = scope;
  const client = useQueryClient();
  const issueQuery = useIssue(company, issueId);
  const issue = issueQuery.data!;
  const navigate = useNavigate();
  const [params, setParams] = useSearchParams();
  const selected = params.get("news");
  const toast = useToast();
  const [text, setText] = useState("");
  const postedCards = useRef(new Set<string>());
  const end = useRef<HTMLDivElement>(null);
  const queryKey = [...scope, "chat", chatId, "messages"];
  const query = useQuery({
    queryKey,
    queryFn: ({ signal }) => api.messages(chatId, signal),
    retry: false,
    refetchInterval: (q) => (q.state.error ? false : 30_000),
  });
  const questionKey = useRef({ body: "", key: "" });
  const post = useMutation({
    mutationFn: (body: PostMessageRequest) => {
      const encoded = JSON.stringify(body);
      if (questionKey.current.body !== encoded)
        questionKey.current = { body: encoded, key: crypto.randomUUID() };
      return api.post(chatId, body, questionKey.current.key);
    },
    onSuccess: (result) => {
      client.setQueryData<ChatResponse>(queryKey, (old) =>
        old
          ? {
              ...old,
              messages: [
                ...old.messages,
                ...result.messages.filter(
                  (message) =>
                    !old.messages.some(
                      (m) => m.message_id === message.message_id,
                    ),
                ),
              ],
              jobs: result.job
                ? [
                    ...old.jobs.filter((j) => j.job_id !== result.job!.job_id),
                    result.job,
                  ]
                : old.jobs,
            }
          : old,
      );
      setText("");
      questionKey.current = { body: "", key: "" };
    },
    onError: (error) => toast(errorText(error)),
    onSettled: () => client.invalidateQueries({ queryKey }),
  });
  const card = useMutation({
    mutationFn: (newsId: string) =>
      api.post(chatId, { kind: "card", news_id: newsId }, crypto.randomUUID()),
    onSuccess: () => client.invalidateQueries({ queryKey }),
    onError: (error) => toast(errorText(error)),
  });
  const retry = useMutation({
    mutationFn: (id: string) => api.retryJob(id, crypto.randomUUID()),
    onSuccess: (job) => {
      client.removeQueries({
        queryKey: [...scope, "chat", chatId, "job", job.job_id],
      });
      void client.invalidateQueries({ queryKey });
    },
    onError: (error) => toast(errorText(error)),
  });
  const data = query.data;
  const activeJobs =
    data?.jobs.filter((job) => ["queued", "running"].includes(job.status)) ||
    [];
  const busy = post.isPending || activeJobs.length > 0;
  const writable = !!data?.chat.can_post && !query.error;
  useEffect(() => {
    if (
      !data ||
      !selected ||
      !writable ||
      postedCards.current.has(selected) ||
      data.messages.some(
        (m) => m.news_id === selected && ["issue", "card"].includes(m.kind),
      )
    )
      return;
    if (
      !issue.delivery?.items.some(
        (item) => item.news_id === selected && item.analysis,
      )
    )
      return;
    postedCards.current.add(selected);
    card.mutate(selected);
  }, [data, selected, writable, issue.delivery, card]);
  const lastId = data?.messages.at(-1)?.message_id;
  const lastKind = data?.messages.at(-1)?.kind;
  useEffect(() => {
    if (lastKind === "question" || lastKind === "followup")
      end.current?.scrollIntoView({ behavior: "smooth" });
    else if (selected)
      document
        .getElementById(`analysis-${selected}`)
        ?.scrollIntoView({ block: "center", behavior: "smooth" });
    else end.current?.scrollIntoView({ behavior: "smooth" });
  }, [lastId, lastKind, selected]);
  function ask(value: string, intent: ChipIntent | null = null) {
    if (!value.trim() || !writable || busy) return;
    post.mutate({
      kind: "question",
      text: value.trim(),
      news_id: selected || null,
      intent,
    });
  }
  const items = issue.delivery?.items || [];
  const selectedItem = items.find(
    (item) => item.news_id === selected && item.analysis,
  );
  const showReadOnlyPreview =
    !writable &&
    selectedItem &&
    !data?.messages.some(
      (m) => m.news_id === selected && ["issue", "card"].includes(m.kind),
    );
  return (
    <main className="d-main is-chat">
      <div className="d-col chat-layout">
        <div className="chat-fixed-head">
          <button
            className="btn btn-ghost back-link"
            onClick={() =>
              navigate(`${companyPath(company.company_id)}/digest`)
            }
          >
            <Icon name="back" size={18} />К дайджесту
          </button>
          <header
            className={`chat-banner ${data && !data.chat.can_post ? "arch" : ""}`}
          >
            <Icon name={writable ? "chat" : "lock"} />
            <div>
              <b>Выпуск от {dayLabel(issue.issue.issue_date)}</b>
              <p>
                {writable
                  ? "Обсуждайте новости этого выпуска. Ответы опираются на сохранённый контекст."
                  : "Архив: доступен только для чтения."}
              </p>
            </div>
            {data && (
              <span className="ttl">
                Ещё {remainingHours(data.chat.expires_at, me.server_time)} ч
              </span>
            )}
          </header>
        </div>
        <div className="chat-scroll">
          {query.isPending ? (
            <Loading />
          ) : query.error ? (
            <ErrorState
              error={query.error}
              retry={
                query.error instanceof Error &&
                "status" in query.error &&
                query.error.status === 410
                  ? undefined
                  : () => void query.refetch()
              }
            />
          ) : (
            data && (
              <>
                <div className="daysep">
                  {dayLabel(issue.issue.issue_date)} · {company.short_name}
                </div>
                <div
                  className="msgs"
                  role="log"
                  aria-label="Сообщения чата"
                  aria-live="polite"
                >
                  {data.messages.map((message) => {
                    const item = items.find(
                      (i) => i.news_id === message.news_id && i.analysis,
                    );
                    return (
                      <article
                        key={message.message_id}
                        id={
                          item && ["issue", "card"].includes(message.kind)
                            ? `analysis-${item.news_id}`
                            : undefined
                        }
                        className={`msg ${message.role === "user" ? "msg-u" : ""} ${selected === item?.news_id ? "hl" : ""}`}
                      >
                        <span
                          className={`av ${message.role === "user" ? "user-av" : ""}`}
                          aria-hidden="true"
                        >
                          {message.role === "user" ? (
                            me.user.initials
                          ) : (
                            <AlfaMark />
                          )}
                        </span>
                        <div className="bubble">
                          <div className="who">
                            {message.role === "user"
                              ? "Вы"
                              : "Бизнес-ассистент"}
                            <time dateTime={message.created_at}>
                              {clockTime(message.created_at)}
                            </time>
                          </div>
                          {message.kind === "issue" && (
                            <>
                              <p>
                                <b>Ваш выпуск готов.</b> Для{" "}
                                {items.filter((i) => i.analysis).length} из{" "}
                                {items.length} новостей подготовлен разбор.
                              </p>
                              <ol className="dl">
                                {items.map((news) => (
                                  <li key={news.news_id}>
                                    {news.analysis ? (
                                      <button
                                        className="dl-item"
                                        onClick={() =>
                                          setParams({ news: news.news_id })
                                        }
                                      >
                                        <span className="n">{news.rank}</span>
                                        {news.title}
                                      </button>
                                    ) : (
                                      <div className="dl-item">
                                        <span className="n">{news.rank}</span>
                                        {news.title}
                                        <span className="sc">Без разбора</span>
                                      </div>
                                    )}
                                  </li>
                                ))}
                              </ol>
                            </>
                          )}
                          {["issue", "card"].includes(message.kind) && item && (
                            <>
                              <Analysis
                                item={item}
                                disclaimer={issue.delivery!.disclaimer}
                              />
                              <NewsTools
                                company={company}
                                item={item}
                                meta={issue.news_meta[item.news_id]}
                              />
                            </>
                          )}
                          {message.kind === "question" && (
                            <>
                              {item && (
                                <p className="note">По новости: {item.title}</p>
                              )}
                              <p className="plain-text">{message.text}</p>
                              {data.jobs
                                .filter(
                                  (job) =>
                                    job.status === "failed" &&
                                    job.job_id === message.job_id,
                                )
                                .map((job) => (
                                  <FailedReply
                                    key={job.job_id}
                                    job={job}
                                    canRetry={writable}
                                    busy={retry.isPending || busy}
                                    onRetry={(id) => retry.mutate(id)}
                                  />
                                ))}
                            </>
                          )}
                          {message.kind === "followup" && message.followup && (
                            <Followup
                              followup={message.followup}
                              items={items}
                              selectedNewsId={message.news_id}
                            />
                          )}
                        </div>
                      </article>
                    );
                  })}
                  {showReadOnlyPreview && (
                    <article
                      className="msg"
                      id={`analysis-${selectedItem.news_id}`}
                    >
                      <span className="av" aria-hidden="true">
                        <AlfaMark />
                      </span>
                      <div className="bubble">
                        <p className="note">
                          Разбор из сохранённого выпуска · просмотр архива
                        </p>
                        <Analysis
                          item={selectedItem}
                          disclaimer={issue.delivery!.disclaimer}
                        />
                        <NewsTools
                          company={company}
                          item={selectedItem}
                          meta={issue.news_meta[selectedItem.news_id]}
                        />
                      </div>
                    </article>
                  )}
                  {activeJobs.map((job) => (
                    <JobWatcher
                      key={job.job_id}
                      scope={memoScope.current}
                      chatId={chatId}
                      job={job}
                    />
                  ))}
                  {busy && (
                    <div className="msg">
                      <span className="av" aria-hidden="true">
                        <AlfaMark />
                      </span>
                      <div className="bubble" role="status">
                        <div className="typing" aria-hidden="true">
                          <span />
                          <span />
                          <span />
                        </div>
                        <p className="note">
                          Готовим ответ по сохранённому выпуску…
                        </p>
                      </div>
                    </div>
                  )}
                  {data.jobs
                    .filter(
                      (job) =>
                        job.status === "failed" &&
                        !data.messages.some(
                          (message) => message.job_id === job.job_id,
                        ),
                    )
                    .map((job) => (
                      <FailedReply
                        key={job.job_id}
                        job={job}
                        canRetry={writable}
                        busy={retry.isPending || busy}
                        onRetry={(id) => retry.mutate(id)}
                      />
                    ))}
                  <div ref={end} />
                </div>
                <div className="inline-promos chat-promos">
                  <DemoPromo placement="right" />
                  <DemoPromo placement="chat" />
                </div>
                <div className="qwrap">
                  <p className="qhint">
                    {selectedItem
                      ? `Уточнить по новости № ${selectedItem.rank}`
                      : "Уточнить по выпуску"}
                  </p>
                  <div className="qchips">
                    {(
                      [
                        ["Почему это важно?", "why"],
                        ["Что проверить?", "todo"],
                        ["На чём основан вывод?", "source"],
                      ] as const
                    ).map(([label, intent]) => (
                      <button
                        className="qchip"
                        key={intent}
                        disabled={!writable || busy}
                        onClick={() => ask(label, intent)}
                      >
                        {label}
                      </button>
                    ))}
                  </div>
                </div>
              </>
            )
          )}
        </div>
        {data && !query.error && (
          <div className="chat-compose">
            {" "}
            <form
              className="composer"
              onSubmit={(e) => {
                e.preventDefault();
                ask(text);
              }}
            >
              <label className="sr-only" htmlFor="question">
                Ваш вопрос по выпуску
              </label>
              <input
                id="question"
                maxLength={4000}
                value={text}
                onChange={(e) => setText(e.target.value)}
                disabled={!writable || busy}
                placeholder={
                  writable
                    ? "Задайте вопрос по выпуску…"
                    : "Архив — только чтение"
                }
              />
              <button
                className="send"
                type="submit"
                aria-label="Отправить вопрос"
                disabled={!writable || busy || !text.trim()}
              >
                <Icon name="send" />
              </button>
            </form>
          </div>
        )}
      </div>
    </main>
  );
}
