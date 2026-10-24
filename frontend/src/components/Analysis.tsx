import type { DeliveryItem, MlFollowupV1 } from "../api/types";
import { dayLabel } from "../lib/format";
import { BankPosition, SourceLink } from "./Shared";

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
        <span className="lbl">Что сказано в источнике</span>
        <blockquote className="plain-text">{analysis.source_quote}</blockquote>
        <div className="cite">
          <SourceLink url={item.url} />
        </div>
      </div>
      <div className="blk">
        <span className="lbl">
          Почему это касается компании <b className="ai">ИИ</b>
        </span>
        <p className="plain-text">{analysis.why_relevant}</p>
      </div>
      <div className="rog">
        {(
          [
            ["Риски", analysis.risks],
            ["Возможности", analysis.opportunities],
            ["Что проверить", analysis.checks],
          ] as const
        ).map(([title, values]) => (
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
      <BankPosition />
      <p className="disc">{disclaimer}</p>
    </section>
  );
}
export function Followup({
  followup,
  items,
}: {
  followup: MlFollowupV1;
  items: DeliveryItem[];
}) {
  return (
    <>
      <b className="ai">ИИ</b>
      {followup.status === "insufficient_context" && (
        <span className="insuff">Недостаточно данных в выпуске</span>
      )}
      <p className="plain-text">{followup.answer}</p>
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
      <BankPosition />
      <p className="disc">{followup.disclaimer}</p>
    </>
  );
}
