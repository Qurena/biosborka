import type {
  CompanyAccess,
  DeliveryItem,
  NewsMeta,
  NewsUserState,
} from "../api/types";
import { clockTime, defaultState } from "../lib/format";
import { useNewsState } from "../hooks";
import { Icon } from "./Icon";
import { NewsTools, SourceSubscribe } from "./NewsTools";
import { SourceLink, useToast } from "./Shared";
import { BankContext } from "./BankContext";

export function NewsCard({
  item,
  company,
  meta,
  state = defaultState,
  primary = false,
  onOpen,
}: {
  item: DeliveryItem;
  company: CompanyAccess;
  meta?: NewsMeta;
  state?: NewsUserState;
  primary?: boolean;
  onOpen: () => void;
}) {
  const mutation = useNewsState(company, item.news_id);
  const toast = useToast();
  return (
    <article
      className={`card clean-news ${primary ? "card-top" : ""} ${state.pinned ? "is-pinned" : ""}`}
      data-testid="news-card"
    >
      <div className="clean-card-topline">
        <span>
          {primary
            ? "Главная новость"
            : `${String(item.rank).padStart(2, "0")} · ${item.source}`}
        </span>
        {primary && <span className="clean-source">{item.source}</span>}
        <time dateTime={item.published_at}>{clockTime(item.published_at)}</time>
        <details className="card-more">
          <summary
            aria-label={`Действия с новостью: ${item.title}`}
            title="Другие действия"
          >
            <Icon name="more" size={22} />
          </summary>
          <div className="card-more-menu">
            <SourceLink url={item.url}>Первоисточник</SourceLink>
            <SourceSubscribe source={item.source} />
            <button
              disabled={mutation.isPending}
              onClick={() => mutation.mutate({ pinned: !state.pinned })}
            >
              <Icon name="pin" size={16} />
              {state.pinned ? "Открепить" : "Закрепить в выпуске"}
            </button>
            <button
              disabled={mutation.isPending}
              onClick={() =>
                void mutation
                  .mutateAsync({ hidden: true })
                  .then(() =>
                    toast("Новость скрыта", () => {
                      void mutation
                        .mutateAsync({ hidden: false })
                        .then(() => toast("Новость возвращена"))
                        .catch(() => undefined);
                    }),
                  )
                  .catch(() => undefined)
              }
            >
              <Icon name="hide" size={16} />
              Скрыть новость
            </button>
          </div>
        </details>
      </div>
      <h2 className="c-title">
        {item.analysis ? (
          <button className="title-button" onClick={onOpen}>
            {item.title}
          </button>
        ) : (
          <SourceLink url={item.url} className="title-button">
            {item.title}
          </SourceLink>
        )}
      </h2>
      <div className="clean-relevance">
        <span>{item.analysis ? "Для вашей компании" : "Первоисточник"}</span>
        <p>
          {item.analysis?.why_relevant ||
            meta?.lead ||
            "Выпуск сохранён без разбора этой новости. Доступен исходный материал."}
        </p>
      </div>
      {item.analysis && <BankContext compact />}
      <footer className="clean-card-footer">
        {item.analysis ? (
          <button className="read-analysis" onClick={onOpen}>
            Разобрать <Icon name="arrow" size={17} />
          </button>
        ) : (
          <SourceLink url={item.url} className="read-analysis">
            Открыть источник
          </SourceLink>
        )}
        <NewsTools compact company={company} item={item} meta={meta} />
      </footer>
    </article>
  );
}
