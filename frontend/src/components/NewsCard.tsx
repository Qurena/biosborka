import { useEffect, useRef, useState } from "react";
import type {
  CompanyAccess,
  DeliveryItem,
  FeedbackValue,
  NewsMeta,
  NewsUserState,
} from "../api/types";
import { useNewsState } from "../hooks";
import { clockTime, defaultState } from "../lib/format";
import { Icon } from "./Icon";
import { SourceLink, useToast } from "./Shared";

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
  const [menu, setMenu] = useState(false);
  const root = useRef<HTMLDivElement>(null);
  const feedbackButton = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    if (!menu) return;
    const outside = (e: PointerEvent) => {
      if (!root.current?.contains(e.target as Node)) setMenu(false);
    };
    const escape = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        setMenu(false);
        feedbackButton.current?.focus();
      }
    };
    document.addEventListener("pointerdown", outside);
    document.addEventListener("keydown", escape);
    return () => {
      document.removeEventListener("pointerdown", outside);
      document.removeEventListener("keydown", escape);
    };
  }, [menu]);
  const feedback: FeedbackValue[] = [
    "Полезно",
    "Не про мой бизнес",
    "Неточный разбор",
    "Уже знал(а)",
  ];
  return (
    <article
      className={`card ${primary ? "card-top" : ""} ${state.pinned ? "is-pinned" : ""}`}
      data-testid="news-card"
    >
      <div className={primary ? "top-grid" : ""}>
        {primary && (
          <div className="big-rank" aria-label={`Ранг ${item.rank}`}>
            {item.rank}
          </div>
        )}
        <div>
          <div className="c-row">
            {primary ? (
              <span className="top-label">Главное для вашего бизнеса</span>
            ) : (
              <span className="rank">{item.rank}</span>
            )}
            {meta?.importance != null && (
              <span className="imp">
                <b>{meta.importance}</b> / 10
              </span>
            )}
            {state.pinned && (
              <span className="badge-pin">
                <Icon name="pin" size={13} />
                Закреплено
              </span>
            )}
          </div>
          <h2 className="c-title">
            <button className="title-button" onClick={onOpen}>
              {item.title}
            </button>
          </h2>
          {meta?.lead && <p className="c-sum">{meta.lead}</p>}
          {item.analysis && (
            <div className="c-why">
              <span>
                <Icon name="spark" size={14} />
                Почему это касается вас <b className="ai">ИИ</b>
              </span>
              <q>{item.analysis.why_relevant}</q>
            </div>
          )}
          <div className="c-meta">
            <span className="src">{item.source}</span>
            <time dateTime={item.published_at}>
              {clockTime(item.published_at)}
            </time>
            {!!meta?.tags.length && (
              <div className="tags">
                {meta.tags.map((tag) => (
                  <span className="tag" key={tag}>
                    {tag}
                  </span>
                ))}
              </div>
            )}
          </div>
        </div>
      </div>
      <div className="c-actions">
        <SourceLink url={item.url} className="act">
          Источник
        </SourceLink>
        <button className="act" onClick={onOpen}>
          <Icon name="chat" size={17} />
          Разобрать
        </button>
        <button
          className={`act ${state.pinned ? "is-on" : ""}`}
          disabled={mutation.isPending}
          aria-pressed={state.pinned}
          onClick={() => mutation.mutate({ pinned: !state.pinned })}
        >
          <Icon name="pin" size={17} />
          {state.pinned ? "Открепить" : "Закрепить"}
        </button>
        <div className="dd" ref={root}>
          <button
            className={`act ${state.feedback ? "is-on" : ""}`}
            ref={feedbackButton}
            aria-expanded={menu}
            aria-haspopup="menu"
            onClick={() => setMenu(!menu)}
          >
            <Icon name="feedback" size={17} />
            Оценить
          </button>
          {menu && (
            <div className="menu" role="menu">
              <p>Помогите улучшить подборку</p>
              {feedback.map((value) => (
                <button
                  key={value}
                  role="menuitemradio"
                  aria-checked={state.feedback === value}
                  onClick={() => {
                    mutation.mutate({ feedback: value });
                    setMenu(false);
                    feedbackButton.current?.focus();
                  }}
                >
                  {value}
                  {state.feedback === value && <Icon name="check" size={15} />}
                </button>
              ))}
            </div>
          )}
        </div>
        <span className="sp" />
        <button
          className="icon-btn"
          disabled={mutation.isPending}
          aria-label={`Скрыть: ${item.title}`}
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
          <Icon name="hide" size={17} />
        </button>
      </div>
    </article>
  );
}
export function Sources({ items }: { items: DeliveryItem[] }) {
  if (!items.length) return null;
  return (
    <section>
      <h2 className="sec-h">
        Без разбора ИИ <small>{items.length}</small>
      </h2>
      <p className="sec-note">
        Источники найдены, но обоснованный разбор не сформирован.
      </p>
      <ul className="srcs">
        {items.map((item) => (
          <li key={item.news_id}>
            <span className="rank">{item.rank}</span>
            <div className="tx">
              <b>{item.title}</b>
              <span className="m">
                {item.source} · {clockTime(item.published_at)}
              </span>
            </div>
            <SourceLink url={item.url} className="icon-btn">
              <Icon name="external" size={19} />
              <span className="sr-only">Открыть источник: {item.title}</span>
            </SourceLink>
          </li>
        ))}
      </ul>
    </section>
  );
}
