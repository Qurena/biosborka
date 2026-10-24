import { createContext, useContext } from "react";
import type { ReactNode } from "react";
import { Icon } from "./Icon";
import { errorText, safeUrl } from "../lib/format";

export const ToastContext = createContext<
  (message: string, undo?: () => void) => void
>(() => undefined);
export const useToast = () => useContext(ToastContext);
export function Logo({ inverse = false }: { inverse?: boolean }) {
  return (
    <div className={`logo ${inverse ? "inv" : ""}`}>
      <span className="logo-m" aria-hidden="true">
        А
      </span>
      Альфа-Бизнес
    </div>
  );
}
export function SourceLink({
  url,
  children = "Первоисточник",
  className = "source-link",
}: {
  url: string;
  children?: ReactNode;
  className?: string;
}) {
  const href = safeUrl(url);
  return href ? (
    <a
      className={className}
      href={href}
      target="_blank"
      rel="noopener noreferrer"
    >
      {children}
      <Icon name="external" size={15} />
    </a>
  ) : (
    <span className="note">Ссылка недоступна</span>
  );
}
export function BankPosition() {
  return (
    <div className="bank" role="note" aria-label="Позиция Альфа-Банка">
      <div className="bank-h">
        <span className="logo-m bank-m" aria-hidden="true">
          А
        </span>
        <b>Позиция Альфа-Банка</b>
        <span className="bank-st">Недоступна</span>
      </div>
      <p>
        Подтверждённые материалы банка по этой теме пока не подключены. Разбор
        выше — интерпретация ИИ, а не мнение банка.
      </p>
    </div>
  );
}
export function Loading({ title = "Загружаем данные…" }: { title?: string }) {
  return (
    <div aria-live="polite" aria-busy="true">
      <p className="note">{title}</p>
      {[1, 2, 3].map((n) => (
        <div className="skel" key={n} aria-hidden="true">
          <i style={{ width: "38%" }} />
          <i />
          <i style={{ width: "74%" }} />
        </div>
      ))}
    </div>
  );
}
export function ErrorState({
  error,
  retry,
}: {
  error: unknown;
  retry?: () => void;
}) {
  return (
    <div className="state err" role="alert">
      <span className="si">
        <Icon name="info" />
      </span>
      <div>
        <h2>Не удалось загрузить данные</h2>
        <p>{errorText(error)}</p>
        {retry && (
          <button className="btn btn-secondary btn-sm" onClick={retry}>
            Повторить запрос
          </button>
        )}
      </div>
    </div>
  );
}
