import { useState } from "react";
import { AlfaMark } from "./AlfaMark";
import { Icon } from "./Icon";
import { useSession } from "../Session";

// Account-wide preference in this standalone prototype, independent of company.
const dismissedPromos = new Set<string>();
const dismissalKey = (placement: string) =>
  `alfa-design-promo-dismissed:${placement}`;
function isDismissed(placement: string) {
  if (dismissedPromos.has(placement)) return true;
  try {
    return localStorage.getItem(dismissalKey(placement)) === "true";
  } catch {
    return false;
  }
}

export function DemoPromo({
  placement,
}: {
  placement: "left" | "right" | "chat";
}) {
  const { user } = useSession();
  const accountPlacement = `${user.user_id}:${placement}`;
  const [hidden, setHidden] = useState(() => isDismissed(accountPlacement));
  const [open, setOpen] = useState(false);
  function dismiss() {
    dismissedPromos.add(accountPlacement);
    try {
      localStorage.setItem(dismissalKey(accountPlacement), "true");
    } catch {
      /* In-memory fallback when storage is unavailable. */
    }
    setHidden(true);
  }
  if (hidden) return null;
  return (
    <>
      <section
        className={`demo-promo demo-promo-${placement}`}
        aria-label={`Рекламный макет ${placement === "left" ? "слева" : "справа"}`}
      >
        <div className="promo-eyebrow">
          <span>Реклама · макет</span>
          <button
            aria-label={`Скрыть рекламный макет ${placement}`}
            onClick={dismiss}
          >
            <Icon name="close" size={14} />
          </button>
        </div>
        <div className="promo-identity">
          <AlfaMark />
          <span>Альфа-Бизнес</span>
        </div>
        <h3>
          {placement === "left"
            ? "Больше возможностей для бизнеса"
            : placement === "chat"
              ? "Возможности для роста"
              : "Решения для вашей команды"}
        </h3>
        <p>
          {placement === "left"
            ? "Сервисы для ежедневных задач."
            : placement === "chat"
              ? "Сервисы под задачи вашей компании."
              : "Предложения из каталога банка."}
        </p>
        <button className="promo-link" onClick={() => setOpen(true)}>
          Посмотреть пример <Icon name="arrow" size={15} />
        </button>
        <small>Тестовый блок, без действующих условий.</small>
      </section>
      {open && (
        <div className="promo-dialog-backdrop" onClick={() => setOpen(false)}>
          <section
            className="promo-dialog"
            role="dialog"
            aria-modal="true"
            aria-labelledby="promo-demo-title"
            onClick={(e) => e.stopPropagation()}
          >
            <AlfaMark />
            <h2 id="promo-demo-title">Пример рекламного размещения</h2>
            <p>
              Сейчас проверяем размер и расположение блока. После подключения
              каталога здесь появятся согласованные материалы, ссылка и сведения
              рекламодателя.
            </p>
            <button
              autoFocus
              className="btn btn-primary"
              onClick={() => setOpen(false)}
            >
              Понятно
            </button>
          </section>
        </div>
      )}
    </>
  );
}
