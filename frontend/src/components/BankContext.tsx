import { useState } from "react";
import { AlfaMark } from "./AlfaMark";
import { Icon } from "./Icon";
import { PreviewDialog } from "./PreviewDialog";
import { config } from "../config";

export function BankContext({ compact = false }: { compact?: boolean }) {
  const [open, setOpen] = useState(false);
  return (
    <>
      {compact ? (
        <button className="bank-context-link" onClick={() => setOpen(true)}>
          <AlfaMark />
          Контекст банка
          <Icon name="document" size={14} />
        </button>
      ) : (
        <section
          className="bank-context-section"
          aria-label="Аналитика Альфа-Банка"
        >
          <header>
            <span>
              <AlfaMark />
              <b>Аналитика Альфа-Банка</b>
            </span>
            <small>
              {config.mode === "mock"
                ? "Макет материала"
                : "Материал не подключён"}
            </small>
          </header>
          <p>
            {config.mode === "mock"
              ? "Связанный отчёт — рядом с выводом, который на него опирается."
              : "К этой новости пока нет подтверждённого материала банка. Вывод ИИ не является позицией банка."}
          </p>
          <button onClick={() => setOpen(true)}>
            <Icon name="document" size={17} />
            Посмотреть материал
            <Icon name="arrow" size={16} />
          </button>
        </section>
      )}
      {open && (
        <PreviewDialog
          title="Материал Альфа-Банка"
          onClose={() => setOpen(false)}
        >
          <div className="bank-document-preview">
            <span className="document-example">
              {config.mode === "mock"
                ? "МАКЕТ · НЕ ЦИТАТА БАНКА"
                : "ПОДТВЕРЖДЁННЫЙ МАТЕРИАЛ НЕ ПОДКЛЮЧЁН"}
            </span>
            <Icon name="document" size={32} />
            <h3>Связанный аналитический отчёт</h3>
            {config.mode === "mock" && (
              <>
                <dl>
                  <div>
                    <dt>Документ</dt>
                    <dd>Название подтверждённого отчёта</dd>
                  </div>
                  <div>
                    <dt>Ссылка в документе</dt>
                    <dd>Страница и дата публикации</dd>
                  </div>
                </dl>
                <blockquote>
                  Здесь будет точная цитата из подключённого материала банка.
                </blockquote>
              </>
            )}
            <p>
              Для этой новости ещё нет материала банка с цитатой и страницей.
              Позиция банка не подменяется выводом ИИ.
            </p>
          </div>
          <button className="btn btn-primary" onClick={() => setOpen(false)}>
            Понятно
          </button>
        </PreviewDialog>
      )}
    </>
  );
}
