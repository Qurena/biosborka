import { useEffect, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { useLocation } from "react-router-dom";
import { config } from "../config";
import { requestLog } from "../api/log";
export function DevPanel() {
  const client = useQueryClient();
  const { pathname } = useLocation();
  const [open, setOpen] = useState(false);
  const [content, setContent] = useState("");
  useEffect(() => {
    setOpen(false);
    setContent("");
  }, [pathname]);
  if (!config.devPanel) return null;
  function refresh() {
    setContent(
      JSON.stringify(
        {
          transport: config.mode,
          requests: requestLog(),
          publicScreenData: client
            .getQueriesData({
              predicate: (query) =>
                ["digest", "session"].includes(String(query.queryKey[0])),
            })
            .map(([scope, data]) => ({ scope, data })),
        },
        null,
        2,
      ),
    );
  }
  return (
    <div className="dev-panel">
      <button
        className="btn btn-secondary btn-sm"
        aria-expanded={open}
        onClick={() => {
          if (!open) refresh();
          setOpen(!open);
        }}
      >
        Данные экрана · dev
      </button>
      {open && (
        <section aria-label="Данные экрана">
          <div className="dev-panel-head">
            <b>Публичные DTO · {config.mode}</b>
            <button className="btn btn-secondary btn-sm" onClick={refresh}>
              Обновить
            </button>
          </div>
          <pre>{content}</pre>
          <p className="note">
            Только режим разработки. Cookie, токены и приватный ML snapshot не
            читаются.
          </p>
        </section>
      )}
    </div>
  );
}
