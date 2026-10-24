import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { useSession } from "../Session";
import { usePersonalData } from "../lib/personalStore";
import { dayLabel, roleNames } from "../lib/format";
import { companyPath, useCompany } from "../components/Shell";
import { Icon } from "../components/Icon";
import { Analysis } from "../components/Analysis";
import { NewsTools, SourceSubscribe } from "../components/NewsTools";
import { SourceLink } from "../components/Shared";

const disclaimer =
  "Аналитика сгенерирована ИИ и не является инвестиционной рекомендацией или позицией Альфа-Банка.";
export function Saved() {
  const { user, companies } = useSession();
  const company = useCompany();
  const data = usePersonalData();
  const navigate = useNavigate();
  const [filter, setFilter] = useState(company.company_id);
  const [search, setSearch] = useState("");
  const entries = Object.values(data.saved).filter(
    (entry) => entry.userId === user.user_id,
  );
  const visible = entries
    .filter(
      (entry) =>
        (filter === "all" || entry.company.company_id === filter) &&
        `${entry.item.title} ${entry.item.source} ${entry.company.short_name}`
          .toLocaleLowerCase("ru")
          .includes(search.toLocaleLowerCase("ru")),
    )
    .sort((a, b) => b.savedAt.localeCompare(a.savedAt));
  return (
    <main className="d-main">
      <div className="d-col saved-page">
        <header className="hero">
          <p className="hero-date">Ваша личная библиотека</p>
          <h1 className="hero-h">
            Сохранённое <span className="library-total">{entries.length}</span>
          </h1>
          <p className="hero-sub">
            Новости и их разборы — чтобы вернуться к важному позже.
          </p>
        </header>
        <div className="library-note">
          <Icon name="bookmark" />
          <p>
            <b>Разбор сохраняется вместе с новостью.</b>
            <br />
            Копии хранятся в этом браузере отдельно от истории чата на 72 часа.
            Очистка данных браузера удалит их.
          </p>
        </div>
        <div className="library-filters">
          <label>
            Компания
            <select value={filter} onChange={(e) => setFilter(e.target.value)}>
              <option value="all">Все мои компании</option>
              {companies.map((co) => (
                <option value={co.company_id} key={co.company_id}>
                  {co.short_name}
                </option>
              ))}
            </select>
          </label>
          <label>
            Поиск
            <input
              type="search"
              placeholder="Название или источник"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
            />
          </label>
        </div>
        {!visible.length ? (
          <section className="library-empty">
            <span className="empty-icon">
              <Icon name="bookmark" size={30} />
            </span>
            <h2>
              {entries.length
                ? "Ничего не найдено"
                : "Здесь будет то, что важно вам"}
            </h2>
            <p>
              {entries.length
                ? "Измените компанию или поисковый запрос."
                : "Нажмите «Сохранить с разбором» под новостью. Она появится здесь вместе с анализом, рисками и ссылкой на источник."}
            </p>
            <button
              className="btn btn-primary"
              onClick={() =>
                navigate(`${companyPath(company.company_id)}/digest`)
              }
            >
              Открыть дайджест <Icon name="arrow" size={17} />
            </button>
          </section>
        ) : (
          <>
            <p className="library-result">Найдено: {visible.length}</p>
            {visible.map((entry) => (
              <article
                className="saved-card"
                key={`${entry.company.company_id}:${entry.item.news_id}`}
                data-testid="saved-card"
              >
                <div className="saved-card-label">
                  <span>
                    <Icon name="bookmarkFilled" size={15} />
                    {entry.company.short_name}
                  </span>
                  <small>Сохранено {dayLabel(entry.savedAt)}</small>
                </div>
                <h2>{entry.item.title}</h2>
                <p className="saved-meta">
                  {entry.item.source} · {dayLabel(entry.item.published_at)} ·{" "}
                  {roleNames[entry.company.recipient_role]}
                </p>
                <p className="saved-teaser">
                  {entry.item.analysis?.why_relevant ||
                    entry.meta?.lead ||
                    "Сохранён первоисточник. Разбор ИИ пока недоступен."}
                </p>
                <div className="saved-source">
                  <SourceLink url={entry.item.url}>Первоисточник</SourceLink>
                  <SourceSubscribe source={entry.item.source} />
                </div>
                {entry.item.analysis ? (
                  <details className="saved-analysis">
                    <summary>
                      Открыть сохранённый разбор{" "}
                      <span>Факт · вывод ИИ · гипотезы</span>
                    </summary>
                    <Analysis item={entry.item} disclaimer={disclaimer} />
                  </details>
                ) : (
                  <p className="local-note">
                    Сохранена новость без разбора. Анализ не был сформирован в
                    момент сохранения.
                  </p>
                )}
                <NewsTools
                  company={entry.company}
                  item={entry.item}
                  meta={entry.meta}
                />
              </article>
            ))}
          </>
        )}
      </div>
    </main>
  );
}
