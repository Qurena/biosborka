import { useState } from "react";
import type { CompanyAccess, DeliveryItem, NewsMeta } from "../api/types";
import { useSession } from "../Session";
import {
  newsKey,
  removeSaved,
  saveNews,
  setFeedback,
  setSubscription,
  sourceKey,
  usePersonalData,
  type NewsFeedback,
} from "../lib/personalStore";
import { useToast } from "./Shared";
import { Icon } from "./Icon";
import { PreviewDialog } from "./PreviewDialog";
import { useNewsState } from "../hooks";
import { negativeFeedback, useKnownFeedback } from "../lib/newsFeedback";
import { errorText } from "../lib/format";
import type { FeedbackValue } from "../api/types";

export function SourceSubscribe({ source }: { source: string }) {
  const { user } = useSession();
  const data = usePersonalData();
  const toast = useToast();
  const active = !!data.subscriptions[sourceKey(user.user_id, source)];
  return (
    <button
      className={`source-subscribe ${active ? "active" : ""}`}
      aria-pressed={active}
      aria-label={`${active ? "Отписаться от" : "Подписаться на"} ${source}`}
      onClick={() => {
        try {
          setSubscription(user.user_id, source, !active);
          toast(
            active
              ? "Подписка отключена"
              : "Подписка сохранена в этом браузере",
          );
        } catch (error) {
          toast((error as Error).message);
        }
      }}
    >
      <Icon name={active ? "check" : "bell"} size={15} />
      {active ? "Вы подписаны" : "Подписаться"}
    </button>
  );
}

export function NewsTools({
  company,
  item,
  meta,
  compact = false,
}: {
  company: CompanyAccess;
  item: DeliveryItem;
  meta?: NewsMeta;
  compact?: boolean;
}) {
  const { user } = useSession();
  const data = usePersonalData();
  const toast = useToast();
  const key = newsKey(user.user_id, company.company_id, item.news_id);
  const saved = data.saved[key];
  const localFeedback = data.feedback[key];
  const serverFeedback = useKnownFeedback(company, item.news_id);
  const feedback =
    serverFeedback !== undefined
      ? serverFeedback === null
        ? undefined
        : {
            value: serverFeedback === "Полезно" ? "useful" : "useless",
            reason: serverFeedback,
            comment: localFeedback?.comment || "",
          }
      : localFeedback;
  const mutation = useNewsState(company, item.news_id);
  const [choice, setChoice] = useState<NewsFeedback["value"] | null>(null);
  const [reason, setReason] = useState("");
  const [comment, setComment] = useState("");
  const [error, setError] = useState("");
  function open(value: NewsFeedback["value"]) {
    setChoice(value);
    setReason(feedback?.reason || "");
    setComment(feedback?.comment || "");
    setError("");
  }
  return (
    <>
      <div className={`news-tools ${compact ? "news-tools-compact" : ""}`}>
        <button
          className={`save-news ${saved ? "saved" : ""}`}
          aria-pressed={!!saved}
          aria-label={
            saved
              ? "Удалить из сохранённого"
              : item.analysis
                ? "Сохранить новость и разбор"
                : "Сохранить новость"
          }
          onClick={() => {
            try {
              if (saved) {
                removeSaved(key);
                toast("Удалено из сохранённого", () => saveNews(saved));
              } else {
                saveNews({
                  userId: user.user_id,
                  company,
                  item,
                  meta,
                  savedAt: new Date().toISOString(),
                });
                toast(
                  item.analysis
                    ? "Новость и разбор сохранены"
                    : "Новость сохранена · разбор пока недоступен",
                );
              }
            } catch (error) {
              toast((error as Error).message);
            }
          }}
          title={
            saved ? "Удалить из сохранённого" : "Сохранить новость и разбор"
          }
        >
          <Icon name={saved ? "bookmarkFilled" : "bookmark"} size={18} />
          {!compact && (saved ? "Сохранено" : "Сохранить с разбором")}
        </button>
        <div
          className="usefulness"
          role="group"
          aria-label="Полезность новости"
        >
          {!compact && <span>Вам полезно?</span>}
          <button
            className={feedback?.value === "useful" ? "selected useful" : ""}
            aria-label="Полезно"
            title="Полезно"
            aria-pressed={feedback?.value === "useful"}
            onClick={() => open("useful")}
          >
            <Icon name="thumbUp" size={17} />
            {!compact && "Полезно"}
          </button>
          <button
            className={feedback?.value === "useless" ? "selected useless" : ""}
            aria-label="Бесполезно"
            title="Бесполезно"
            aria-pressed={feedback?.value === "useless"}
            onClick={() => open("useless")}
          >
            <Icon name="thumbDown" size={17} />
            {!compact && "Бесполезно"}
          </button>
        </div>
        {!compact && feedback && (
          <p className="feedback-received">
            <Icon name="check" size={13} />
            Оценка сохранена{feedback.comment ? " · с комментарием" : ""}
          </p>
        )}
      </div>
      {choice && (
        <PreviewDialog title="Обратная связь" onClose={() => setChoice(null)}>
          <p className="dialog-news-title">{item.title}</p>
          <form
            onSubmit={(event) => {
              event.preventDefault();
              if (mutation.isPending) return;
              const value: FeedbackValue =
                choice === "useful" ? "Полезно" : (reason as FeedbackValue);
              void mutation
                .mutateAsync({ feedback: value })
                .then(() => {
                  try {
                    setFeedback(key, {
                      value: choice,
                      reason: choice === "useless" ? reason : "",
                      comment: comment.trim(),
                      updatedAt: new Date().toISOString(),
                    });
                    setChoice(null);
                    toast("Оценка сохранена. Спасибо за обратную связь.");
                  } catch {
                    setChoice(null);
                    toast(
                      "Оценка сохранена на сервере; браузер не разрешил сохранить комментарий.",
                    );
                  }
                })
                .catch((error) => setError(errorText(error)));
            }}
          >
            <fieldset className="feedback-choice">
              <legend>Насколько полезна эта новость?</legend>
              {(["useful", "useless"] as const).map((value) => (
                <label
                  className={choice === value ? "checked" : ""}
                  key={value}
                >
                  <input
                    type="radio"
                    name="usefulness"
                    value={value}
                    checked={choice === value}
                    onChange={() => setChoice(value)}
                  />
                  <Icon
                    name={value === "useful" ? "thumbUp" : "thumbDown"}
                    size={20}
                  />
                  {value === "useful" ? "Полезно" : "Бесполезно"}
                </label>
              ))}
            </fieldset>
            {choice === "useless" && (
              <label className="fld">
                Что можно улучшить?
                <select
                  required
                  value={
                    negativeFeedback.includes(
                      reason as Exclude<FeedbackValue, "Полезно">,
                    )
                      ? reason
                      : ""
                  }
                  onChange={(e) => setReason(e.target.value)}
                >
                  <option value="">Выберите причину</option>
                  {negativeFeedback.map((value) => (
                    <option key={value}>{value}</option>
                  ))}
                </select>
              </label>
            )}
            <label className="fld">
              Комментарий <span className="optional">необязательно</span>
              <textarea
                rows={3}
                maxLength={500}
                placeholder="Что стоит учитывать в следующих подборках?"
                value={comment}
                onChange={(e) => setComment(e.target.value)}
              />
            </label>
            <p className="local-note">
              Оценка сохраняется в вашем профиле. Комментарий — только в этом
              браузере.
            </p>
            {error && (
              <p role="alert" className="form-error">
                {error}
              </p>
            )}
            <div className="dialog-actions">
              <button
                disabled={mutation.isPending}
                className="btn btn-ghost"
                type="button"
                onClick={() => setChoice(null)}
              >
                Отмена
              </button>
              <button
                disabled={mutation.isPending}
                className="btn btn-primary"
                type="submit"
              >
                {mutation.isPending ? "Сохраняем…" : "Отправить оценку"}
              </button>
            </div>
          </form>
        </PreviewDialog>
      )}
    </>
  );
}
