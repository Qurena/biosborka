import { useState } from "react";
import { PreviewDialog } from "./PreviewDialog";
import { Icon } from "./Icon";

export function ManagerAction({ title }: { title: string }) {
  const [open, setOpen] = useState(false);
  const [done, setDone] = useState(false);
  const [contact, setContact] = useState("");
  const [channel, setChannel] = useState("call");
  return (
    <>
      <div className="manager-action">
        <div>
          <b>Обсудить с менеджером</b>
          <p>Уточнить, как событие может затронуть вашу компанию.</p>
        </div>
        <button
          className="btn btn-secondary btn-sm"
          onClick={() => {
            setDone(false);
            setOpen(true);
          }}
        >
          Связаться <Icon name="arrow" size={15} />
        </button>
      </div>
      {open && (
        <PreviewDialog
          title={done ? "Заявка подготовлена" : "Связаться с менеджером"}
          onClose={() => setOpen(false)}
        >
          {done ? (
            <div className="request-done">
              <Icon name="check" size={32} />
              <h3>Так будет выглядеть подтверждение</h3>
              <p>
                Это демонстрация. Заявка не отправлена, менеджер не получил
                контакты.
              </p>
              <button
                className="btn btn-primary"
                onClick={() => setOpen(false)}
              >
                Понятно
              </button>
            </div>
          ) : (
            <form
              onSubmit={(e) => {
                e.preventDefault();
                setDone(true);
                setContact("");
              }}
            >
              <p className="dialog-news-title">По новости: {title}</p>
              <label className="fld">
                Как связаться
                <select
                  value={channel}
                  onChange={(e) => setChannel(e.target.value)}
                >
                  <option value="call">Запросить звонок</option>
                  <option value="email">Получить ответ по почте</option>
                </select>
              </label>
              <label className="fld">
                {channel === "call" ? "Телефон" : "Электронная почта"}
                <input
                  type={channel === "call" ? "tel" : "email"}
                  value={contact}
                  onChange={(e) => setContact(e.target.value)}
                  placeholder={
                    channel === "call"
                      ? "+7 (___) ___-__-__"
                      : "name@company.ru"
                  }
                  required
                  maxLength={100}
                />
              </label>
              <p className="local-note">
                Проверяем сценарий интерфейса. Заявка и контакты никуда не
                отправляются и не сохраняются.
              </p>
              <div className="dialog-actions">
                <button
                  type="button"
                  className="btn btn-ghost"
                  onClick={() => setOpen(false)}
                >
                  Отмена
                </button>
                <button type="submit" className="btn btn-primary">
                  Проверить заявку
                </button>
              </div>
            </form>
          )}
        </PreviewDialog>
      )}
    </>
  );
}
