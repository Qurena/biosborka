import { useState } from "react";
import type { ReactNode } from "react";
import {
  MutationCache,
  QueryCache,
  QueryClient,
  QueryClientProvider,
  useQueryClient,
} from "@tanstack/react-query";
import {
  BrowserRouter,
  Navigate,
  Outlet,
  Route,
  Routes,
  useNavigate,
  useParams,
  useLocation,
} from "react-router-dom";
import { ApiError } from "./api/client";
import type { Scenario } from "./api/types";
import { getMockScenario, setMockScenario } from "./api/mock/adapter";
import { config } from "./config";
import { SessionContext, useMe } from "./Session";
import { Shell, companyPath } from "./components/Shell";
import { ErrorState, Loading, ToastContext } from "./components/Shared";
import { Icon } from "./components/Icon";
import { Login } from "./pages/Login";
import { Digest } from "./pages/Digest";
import { Chat } from "./pages/Chat";
import { Saved } from "./pages/Saved";
import { BusinessHome } from "./pages/BusinessHome";
import { Subscriptions } from "./pages/Subscriptions";
import { Summary } from "./pages/Summary";
import { DevPanel } from "./components/DevPanel";

function unauthorized(error: Error) {
  if (error instanceof ApiError && error.status === 401) {
    void client.cancelQueries({ queryKey: ["digest"] });
    client.removeQueries({ queryKey: ["digest"] });
    client.setQueryData(["session"], null);
  }
}
const client = new QueryClient({
  queryCache: new QueryCache({
    onError: (error, query) => {
      if (query.queryKey[0] !== "session") unauthorized(error);
      else if (error instanceof ApiError && error.status === 401) {
        void client.cancelQueries({ queryKey: ["digest"] });
        client.removeQueries({ queryKey: ["digest"] });
      }
    },
  }),
  mutationCache: new MutationCache({ onError: unauthorized }),
  defaultOptions: {
    queries: { retry: false, staleTime: 2000 },
    mutations: { retry: false },
  },
});

function Authenticated() {
  const query = useMe();
  if (query.isPending)
    return (
      <div className="center-state">
        <Loading />
      </div>
    );
  if (
    (query.error instanceof ApiError && query.error.status === 401) ||
    (!query.isPending && !query.data && !query.error)
  )
    return <Navigate to="/login" replace />;
  if (query.error)
    return (
      <div className="center-state">
        <ErrorState error={query.error} retry={() => void query.refetch()} />
      </div>
    );
  if (!query.data?.companies.length)
    return (
      <div className="center-state">
        <p>Для профиля нет доступных компаний.</p>
      </div>
    );
  return (
    <SessionContext.Provider value={query.data}>
      <Outlet />
    </SessionContext.Provider>
  );
}
function Home() {
  const query = useMe();
  return query.data ? (
    <Navigate
      to={`${companyPath(query.data.companies[0].company_id)}/home`}
      replace
    />
  ) : (
    <Navigate to="/login" replace />
  );
}
function PrototypeRoute() {
  const { companyId = "", issueId } = useParams();
  const { pathname, search } = useLocation();
  const target = issueId
    ? `${companyPath(companyId)}/issues/${encodeURIComponent(issueId)}/chat`
    : `${companyPath(companyId)}/${pathname.endsWith("/summary") ? "summary" : "digest"}`;
  return <Navigate to={target + search} replace />;
}
function ModeBanner() {
  const queryClient = useQueryClient();
  const navigate = useNavigate();
  const [scenario, setScenario] = useState<Scenario>(getMockScenario());
  if (config.mode !== "mock") return null;
  return (
    <aside className="mode-banner" aria-label="Демонстрационный режим">
      <b>MOCK · синтетические данные</b>
      <span>
        Имена, новости и ответы показаны только для проверки интерфейса.
      </span>
      {config.devPanel && (
        <label>
          Сценарий{" "}
          <select
            aria-label="Сценарий выпуска"
            value={scenario}
            onChange={(event) => {
              const next = event.target.value as Scenario;
              setScenario(next);
              void queryClient
                .cancelQueries({ queryKey: ["digest"] })
                .then(() => {
                  setMockScenario(next);
                  queryClient.removeQueries({ queryKey: ["digest"] });
                  const me = queryClient.getQueryData<{
                    companies: { company_id: string }[];
                  }>(["session"]);
                  if (me)
                    navigate(
                      `${companyPath(me.companies[0].company_id)}/digest`,
                    );
                });
            }}
          >
            {[
              "ready",
              "queued",
              "running",
              "failed",
              "no_supported_cards",
              "no_candidates",
              "retrieval_only",
            ].map((value) => (
              <option key={value}>{value}</option>
            ))}
          </select>
        </label>
      )}
    </aside>
  );
}
function Toasts({ children }: { children: ReactNode }) {
  const [toasts, setToasts] = useState<
    { id: string; message: string; undo?: () => void }[]
  >([]);
  const close = (id: string) =>
    setToasts((old) => old.filter((toast) => toast.id !== id));
  function notify(message: string, undo?: () => void) {
    const id = crypto.randomUUID();
    setToasts((old) => [...old.slice(-2), { id, message, undo }]);
    window.setTimeout(() => close(id), 7000);
  }
  return (
    <ToastContext.Provider value={notify}>
      {children}
      <div id="toasts" aria-live="polite">
        {toasts.map((toast) => (
          <div className="toast" key={toast.id}>
            <span>{toast.message}</span>
            {toast.undo && (
              <button
                onClick={() => {
                  toast.undo?.();
                  close(toast.id);
                }}
              >
                Отменить
              </button>
            )}
            <button
              aria-label="Закрыть уведомление"
              onClick={() => close(toast.id)}
            >
              <Icon name="close" size={16} />
            </button>
          </div>
        ))}
      </div>
    </ToastContext.Provider>
  );
}
export function App() {
  return (
    <QueryClientProvider client={client}>
      <BrowserRouter
        future={{ v7_startTransition: true, v7_relativeSplatPath: true }}
      >
        <div className="frame">
          <Toasts>
            <ModeBanner />
            <DevPanel />
            <Routes>
              <Route path="/login" element={<Login />} />
              <Route element={<Authenticated />}>
                <Route
                  path="/c/:companyId/digest"
                  element={<PrototypeRoute />}
                />
                <Route
                  path="/c/:companyId/chat/:issueId"
                  element={<PrototypeRoute />}
                />
                <Route
                  path="/c/:companyId/summary"
                  element={<PrototypeRoute />}
                />
                <Route path="/" element={<Home />} />
                <Route path="/companies/:companyId" element={<Shell />}>
                  <Route path="home" element={<BusinessHome />} />
                  <Route path="saved" element={<Saved />} />
                  <Route path="sources" element={<Subscriptions />} />
                  <Route path="digest" element={<Digest />} />
                  <Route path="issues/:issueId/chat" element={<Chat />} />
                  <Route path="summary" element={<Summary />} />
                </Route>
              </Route>
              <Route path="*" element={<Navigate to="/" replace />} />
            </Routes>
          </Toasts>
        </div>
      </BrowserRouter>
    </QueryClientProvider>
  );
}
