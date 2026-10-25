import type { DeliveryItem, MlFollowupV1 } from "../api/types";
import { dayLabel } from "../lib/format";
import { SourceLink } from "./Shared";
import { BankContext } from "./BankContext";
import { ManagerAction } from "./ManagerAction";

export function Analysis({
  item,
  disclaimer,
}: {
  item: DeliveryItem;
  disclaimer: string;
}) {
  if (!item.analysis) return null;
  const analysis = item.analysis;
  return (
    <section className="an">
      <h3>{item.title}</h3>
      <p className="meta">
        {item.source} · {dayLabel(item.published_at)} · ранг {item.rank}
      </p>
      <div className="blk">
        <span className="lbl">
          <span className="content-label fact-label">ФАКТ ИЗ ИСТОЧНИКА</span>{" "}
          Что сказано в публикации
        </span>
        <blockquote className="plain-text">{analysis.source_quote}</blockquote>
        <div className="cite">
          <SourceLink url={item.url} />
        </div>
      </div>
      <BankContext />
      <div className="blk ai-conclusion">
        <span className="lbl">
          <span className="content-label ai-label">ВЫВОД ИИ</span> Почему это
          касается компании
        </span>
        <p className="plain-text">{analysis.why_relevant}</p>
      </div>
      <p className="scenario-caption">
        Возможные последствия · гипотезы ИИ, требуют проверки
      </p>
      <div className="rog">
        {(
          [
            ["Риски", analysis.risks],
            ["Возможности", analysis.opportunities],
            ["Что проверить", analysis.checks],
          ] as const
        )
          .filter(([, values]) => values.length > 0)
          .map(([title, values]) => (
            <div key={title}>
              <span className="lbl">{title}</span>
              {values.length ? (
                <ul>
                  {values.map((value, i) => (
                    <li className="plain-text" key={i}>
                      {value}
                    </li>
                  ))}
                </ul>
              ) : (
                <p className="none">Не указаны</p>
              )}
            </div>
          ))}
      </div>
      <ManagerAction title={item.title} />
      <p className="disc">{disclaimer}</p>
    </section>
  );
}
export function Followup({
  followup,
  items,
  selectedNewsId,
}: {
  followup: MlFollowupV1;
  items: DeliveryItem[];
  selectedNewsId?: string | null;
}) {
  return (
    <>
      <b className="ai">ИИ</b>
      {followup.status === "insufficient_context" && (
        <span className="insuff">Недостаточно данных в выпуске</span>
      )}
      <p className="plain-text ai-followup-answer">{followup.answer}</p>
      {followup.citations.length === 0 && (
        <div className="cite context-sources">
          <p>Источники контекста</p>
          <ul>
            {items
              .filter(
                (item) => !selectedNewsId || item.news_id === selectedNewsId,
              )
              .map((item) => (
                <li key={item.news_id}>
                  <SourceLink url={item.url}>
                    {item.title} · {item.source}
                  </SourceLink>
                </li>
              ))}
          </ul>
        </div>
      )}
      {followup.citations.map((citation, i) => {
        const item = items.find((news) => news.news_id === citation.news_id);
        return (
          <div className="cite" key={i}>
            <blockquote className="plain-text">
              {citation.source_quote}
            </blockquote>
            {item && (
              <div className="src-line">
                <SourceLink url={item.url}>{item.source}</SourceLink>
              </div>
            )}
          </div>
        );
      })}
      <details className="followup-bank">
        <summary>Материалы банка к этому разбору</summary>
        <BankContext />
      </details>
      <p className="disc">{followup.disclaimer}</p>
    </>
  );
}
