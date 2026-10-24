import { Fragment, useEffect } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useNavigate } from "react-router-dom";
import { api } from "../api";
import { useIssue, useScope } from "../hooks";
import { useSession } from "../Session";
import { dayLabel, errorText, issueState, partitionNews } from "../lib/format";
import { chatPath, useCompany } from "../components/Shell";
import { ErrorState, Loading, useToast } from "../components/Shared";
import { NewsCard } from "../components/NewsCard";
import { DemoPromo } from "../components/DemoPromo";
import { Icon } from "../components/Icon";

export function Digest() {
  const company = useCompany();
  const me = useSession();
  const query = useIssue(company);
  const scope = useScope(company);
  const client = useQueryClient();
  const navigate = useNavigate();
  const toast = useToast();
  const retry = useMutation({
    mutationFn: () =>
      api.retryIssue(query.data!.issue.issue_id, crypto.randomUUID()),
    onSuccess: (data) => {
      if (
        client.getQueryData<{ user: { user_id: string } }>(["session"])?.user
          .user_id !== me.user.user_id
      )
        return;
      client.setQueryData([...scope, "issue", `today:${me.today}`], data);
      void client.invalidateQueries({ queryKey: [...scope, "issues"] });
    },
    onError: (error) => toast(errorText(error)),
  });
  const data = query.data;
  const parts = data ? partitionNews(data) : null;
  const state = data && issueState(data);
  const chatId = data?.issue.chat?.chat_id;
  const companyId = company.company_id;
  const userId = me.user.user_id;
  const role = company.recipient_role;
  useEffect(() => {
    if (chatId)
      void client.invalidateQueries({
        queryKey: ["digest", userId, companyId, role, "issues"],
      });
  }, [chatId, client, companyId, userId, role]);
  function open(news: string) {
    if (data?.issue.chat)
      navigate(
        chatPath(company.company_id, data.issue.issue_id) +
          `?news=${encodeURIComponent(news)}`,
      );
  }
  return (
    <main className="d-main">
      <div className="d-col">
        <header className="hero">
          <p className="hero-date">{dayLabel(me.today)} · Ежедневный выпуск</p>
          <h1 className="hero-h">Главное для вашего бизнеса</h1>
          <p className="hero-sub">
            {company.short_name} · новости с учётом вашей роли
          </p>
        </header>
        {query.isPending ? (
          <Loading title="Открываем выпуск…" />
        ) : query.error ? (
          <ErrorState error={query.error} retry={() => void query.refetch()} />
        ) : (
          data &&
          parts && (
            <>
              {["queued", "running"].includes(state || "") && (
                <Loading
                  title={
                    state === "queued"
                      ? "Выпуск в очереди. Подготовка начнётся, когда освободится worker."
                      : "Готовим выпуск. Можно вернуться на эту страницу позже."
                  }
                />
              )}
              {state === "failed" && (
                <div className="state err" role="alert">
                  <span className="si">
                    <Icon name="info" />
                  </span>
                  <div>
                    <h2>Выпуск не подготовлен</h2>
                    <p>{errorText({ code: data.issue.job.error?.code })}</p>
                    <p className="note">
                      Код: {data.issue.job.error?.code || "UNKNOWN"} · этап:{" "}
                      {data.issue.job.error?.stage || "unknown"}
                    </p>
                    {data.issue.job.error?.retryable && (
                      <button
                        className="btn btn-secondary"
                        disabled={retry.isPending}
                        onClick={() => retry.mutate()}
                      >
                        Повторить подготовку
                      </button>
                    )}
                  </div>
                </div>
              )}
              {state === "no_candidates" && (
                <div className="state">
                  <span className="si">
                    <Icon name="news" />
                  </span>
                  <div>
                    <h2>Подходящих новостей пока нет</h2>
                    <p>
                      В сохранённом окне поиска не нашлось кандидатов для этого
                      выпуска.
                    </p>
                  </div>
                </div>
              )}
              {state === "no_supported_cards" && (
                <div className="state">
                  <span className="si">
                    <Icon name="info" />
                  </span>
                  <div>
                    <h2>Нет обоснованных разборов</h2>
                    <p>
                      Для профиля компании в этом выпуске нет подходящего
                      разбора. Ниже доступны первоисточники.
                    </p>
                  </div>
                </div>
              )}
              {state === "retrieval_only" && (
                <div className="state">
                  <span className="si">
                    <Icon name="news" />
                  </span>
                  <div>
                    <h2>Выполнен только поиск</h2>
                    <p>
                      Аналитика для этого выпуска не сформирована. Подготовка
                      разбора сейчас не выполняется.
                    </p>
                  </div>
                </div>
              )}
              {state === "ready" && (
                <>
                  {[
                    ...parts.analyzed.filter(
                      (item) => data.user_state[item.news_id]?.pinned,
                    ),
                    ...parts.analyzed.filter(
                      (item) => !data.user_state[item.news_id]?.pinned,
                    ),
                  ].map((item, index, ordered) => (
                    <Fragment key={item.news_id}>
                      {index === 0 && data.user_state[item.news_id]?.pinned && (
                        <h2 className="sec-h">Закреплённые</h2>
                      )}
                      {index > 0 &&
                        data.user_state[ordered[index - 1].news_id]?.pinned &&
                        !data.user_state[item.news_id]?.pinned && (
                          <h2 className="sec-h">Остальные новости</h2>
                        )}
                      <NewsCard
                        company={company}
                        item={item}
                        meta={data.news_meta[item.news_id]}
                        state={data.user_state[item.news_id]}
                        primary={item.news_id === parts.primary?.news_id}
                        onOpen={() => open(item.news_id)}
                      />
                      {index === 1 && (
                        <div className="inline-promos feed-promos">
                          <DemoPromo placement="right" />
                        </div>
                      )}
                    </Fragment>
                  ))}
                </>
              )}
              {parts.sources.map((item) => (
                <NewsCard
                  key={item.news_id}
                  company={company}
                  item={item}
                  meta={data.news_meta[item.news_id]}
                  state={data.user_state[item.news_id]}
                  onOpen={() => undefined}
                />
              ))}
              {!!parts.hidden.length && (
                <div className="hidden-note">
                  Скрыто новостей: {parts.hidden.length}
                  <button
                    className="btn btn-ghost"
                    onClick={() => {
                      for (const item of parts.hidden)
                        void api
                          .newsState(company.company_id, item.news_id, {
                            hidden: false,
                          })
                          .then(() =>
                            client.invalidateQueries({
                              queryKey: [...scope, "issue"],
                            }),
                          )
                          .catch((error) => toast(errorText(error)));
                    }}
                  >
                    Показать снова
                  </button>
                </div>
              )}
              {data.issue.chat && (
                <div className="feed-end">
                  <button
                    className="btn btn-secondary"
                    onClick={() =>
                      navigate(
                        chatPath(company.company_id, data.issue.issue_id),
                      )
                    }
                  >
                    <Icon name="chat" />
                    Открыть чат выпуска
                  </button>
                </div>
              )}
              {data.delivery?.ai_generated && (
                <p className="foot-note">{data.delivery.disclaimer}</p>
              )}
            </>
          )
        )}
      </div>
    </main>
  );
}
