import { useQueries, useQuery } from "@tanstack/react-query";
import { useNavigate } from "react-router-dom";
import { api } from "../api";
import { useScope } from "../hooks";
import { dayLabel, summaryNews } from "../lib/format";
import { chatPath, useCompany } from "../components/Shell";
import { ErrorState, Loading, SourceLink } from "../components/Shared";
import { NewsTools } from "../components/NewsTools";
import { Icon } from "../components/Icon";

export function Summary() {
  const company = useCompany();
  const scope = useScope(company);
  const navigate = useNavigate();
  const list = useQuery({
    queryKey: [...scope, "issues"],
    queryFn: ({ signal }) => api.issues(company.company_id, signal),
    retry: false,
  });
  const queries = useQueries({
    queries: (list.data?.issues || []).map((issue) => ({
      queryKey: [...scope, "issue", issue.issue_id],
      queryFn: ({ signal }: { signal: AbortSignal }) =>
        api.issue(issue.issue_id, signal),
      retry: false,
    })),
  });
  const saved = queries.flatMap((query) => (query.data ? [query.data] : []));
  const items = summaryNews(saved);
  const loading = list.isPending || queries.some((query) => query.isPending);
  const error = list.error || queries.find((query) => query.error)?.error;
  return (
    <main className="d-main">
      <div className="d-col">
        <header className="hero">
          <p className="hero-date">Сохранённые выпуски · последние 72 часа</p>
          <h1 className="hero-h">Сводка за 3 дня</h1>
          <p className="hero-sub">
            Все доступные новости {company.short_name}, без повторов. Сначала
            новые дни, затем ранг внутри выпуска.
          </p>
        </header>
        {loading ? (
          <Loading />
        ) : error ? (
          <ErrorState error={error} retry={() => void list.refetch()} />
        ) : (
          <>
            <div className="ctiles">
              {list.data.issues.map((issue) => (
                <article
                  className={`ctile ${issue.chat?.can_post ? "" : "arch"}`}
                  key={issue.issue_id}
                >
                  <span className="ic">
                    <Icon name={issue.chat?.can_post ? "chat" : "history"} />
                  </span>
                  <div>
                    <b>{dayLabel(issue.issue_date)}</b>
                    <small>
                      {issue.job.status === "succeeded"
                        ? `${issue.items_count || 0} новостей`
                        : issue.job.status === "failed"
                          ? "Ошибка подготовки"
                          : "Подготовка"}
                    </small>
                    <small>
                      {issue.chat?.can_post
                        ? "Чат доступен"
                        : issue.chat
                          ? "Архив · только чтение"
                          : "Без чата"}
                    </small>
                  </div>
                  {issue.chat && (
                    <button
                      className="btn btn-secondary btn-sm"
                      onClick={() =>
                        navigate(chatPath(company.company_id, issue.issue_id))
                      }
                    >
                      Открыть чат
                    </button>
                  )}
                </article>
              ))}
            </div>
            {!list.data.issues.length && (
              <div className="state">
                <div>
                  <h2>Сохранённых выпусков пока нет</h2>
                  <p>
                    Откройте сегодняшний дайджест, чтобы создать первый выпуск.
                  </p>
                </div>
              </div>
            )}
            <h2 className="sec-h">
              Новости без повторов <small>{items.length}</small>
            </h2>
            {items.map(({ item, date, issueId }) => (
              <article className="hcard" key={item.news_id}>
                <div className="c-row">
                  <span className="dayl">{dayLabel(date)}</span>
                  <span className="rank">Ранг {item.rank}</span>
                  {item.analysis && <b className="ai">ИИ</b>}
                </div>
                <h3>{item.title}</h3>
                {item.analysis ? (
                  <p className="why">
                    <b>Для компании:</b> {item.analysis.why_relevant}
                  </p>
                ) : (
                  <p className="why none">Без разбора ИИ</p>
                )}
                <div className="c-meta">
                  {item.source}
                  <SourceLink url={item.url} />
                </div>
                {item.analysis && (
                  <div className="c-actions">
                    <button
                      className="act"
                      onClick={() =>
                        navigate(
                          chatPath(company.company_id, issueId) +
                            `?news=${item.news_id}`,
                        )
                      }
                    >
                      <Icon name="chat" size={17} />
                      Посмотреть разбор
                    </button>
                  </div>
                )}
                <NewsTools company={company} item={item} />
              </article>
            ))}
          </>
        )}
      </div>
    </main>
  );
}
