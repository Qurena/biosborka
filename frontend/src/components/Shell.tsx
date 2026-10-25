import { DemoPromo } from "./DemoPromo";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import {
  Navigate,
  Outlet,
  useNavigate,
  useOutletContext,
  useParams,
  useLocation,
} from "react-router-dom";
import { api } from "../api";
import type { CompanyAccess } from "../api/types";
import { useScope } from "../hooks";
import { useSession } from "../Session";
import { dayLabel, errorText, roleNames } from "../lib/format";
import { Icon } from "./Icon";
import { Logo, useToast } from "./Shared";

export const companyPath = (id: string) =>
  `/companies/${encodeURIComponent(id)}`;
export const chatPath = (companyId: string, issueId: string) =>
  `${companyPath(companyId)}/issues/${encodeURIComponent(issueId)}/chat`;
export function useCompany() {
  return useOutletContext<CompanyAccess>();
}
export function Shell() {
  const me = useSession();
  const { companyId } = useParams();
  const company = me.companies.find((c) => c.company_id === companyId);
  if (!company)
    return (
      <Navigate
        to={`${companyPath(me.companies[0].company_id)}/digest`}
        replace
      />
    );
  return (
    <CompanyShell
      key={`${me.user.user_id}:${company.company_id}:${company.recipient_role}`}
      company={company}
    />
  );
}
function CompanyShell({ company }: { company: CompanyAccess }) {
  const me = useSession();
  const scope = useScope(company);
  const navigate = useNavigate();
  const client = useQueryClient();
  const toast = useToast();
  const params = useParams();
  const list = useQuery({
    queryKey: [...scope, "issues"],
    queryFn: ({ signal }) => api.issues(company.company_id, signal),
    retry: false,
  });
  const location = useLocation();
  const page = location.pathname.endsWith("/summary")
    ? "summary"
    : location.pathname.endsWith("/saved")
      ? "saved"
      : location.pathname.endsWith("/sources")
        ? "sources"
        : location.pathname.endsWith("/home")
          ? "home"
          : params.issueId
            ? "chat"
            : "digest";
  async function logout() {
    try {
      await api.logout();
      await client.cancelQueries();
      client.clear();
      navigate("/login", { replace: true });
    } catch (error) {
      toast(errorText(error));
    }
  }
  return (
    <div className="d">
      <header className="d-head">
        <Logo />
        <nav className="crumbs" aria-label="Хлебные крошки">
          <button
            onClick={() =>
              navigate(`${companyPath(company.company_id)}/digest`)
            }
          >
            Бизнес-дайджест
          </button>
          <span aria-hidden="true">/</span>
          <span aria-current="page">
            {page === "chat"
              ? "Чат выпуска"
              : page === "summary"
                ? "Сводка"
                : page === "saved"
                  ? "Сохранённое"
                  : page === "sources"
                    ? "Источники"
                    : page === "home"
                      ? "Главная"
                      : "Сегодня"}
          </span>
        </nav>
        <span className="sp" />
        <div className="d-co">
          {company.short_name}
          <small>{roleNames[company.recipient_role]}</small>
        </div>
        <span className="d-date">{dayLabel(me.today)}</span>
        <div className="user">
          <span className="ava">{me.user.initials}</span>
          <div>
            {me.user.full_name}
            <small>{me.user.position}</small>
          </div>
        </div>
        <button
          className="icon-btn"
          aria-label="Выйти"
          onClick={() => void logout()}
        >
          <Icon name="logout" />
        </button>
      </header>
      <div className="d-body">
        <aside className="d-side">
          <section>
            <h2 className="side-h">
              Мои компании{" "}
              <span className="company-count">{me.companies.length}</span>
            </h2>
            <div className="co-list">
              {me.companies.map((co) => (
                <button
                  key={co.company_id}
                  className="co"
                  aria-current={
                    co.company_id === company.company_id ? "true" : undefined
                  }
                  onClick={() =>
                    navigate(`${companyPath(co.company_id)}/digest`)
                  }
                >
                  <span className="co-i">{co.initials}</span>
                  <span>
                    <b>{co.short_name}</b>
                    <span className="ind">{co.industry}</span>
                  </span>
                </button>
              ))}
            </div>
          </section>
          <nav className="snav" aria-label="Разделы">
            <button
              aria-current={page === "home" ? "page" : undefined}
              onClick={() =>
                navigate(`${companyPath(company.company_id)}/home`)
              }
            >
              <Icon name="home" />
              Главная
            </button>
            <button
              aria-current={page === "digest" ? "page" : undefined}
              onClick={() =>
                navigate(`${companyPath(company.company_id)}/digest`)
              }
            >
              <Icon name="news" />
              Дайджест сегодня
            </button>
            <button
              aria-current={page === "summary" ? "page" : undefined}
              onClick={() =>
                navigate(`${companyPath(company.company_id)}/summary`)
              }
            >
              <Icon name="history" />
              Сводка за 3 дня
            </button>
            <button
              aria-current={page === "saved" ? "page" : undefined}
              onClick={() =>
                navigate(`${companyPath(company.company_id)}/saved`)
              }
            >
              <Icon name="bookmark" />
              Сохранённое
            </button>
            <button
              aria-current={page === "sources" ? "page" : undefined}
              onClick={() =>
                navigate(`${companyPath(company.company_id)}/sources`)
              }
            >
              <Icon name="bell" />
              Источники и подписки
            </button>
          </nav>
          <section>
            <h2 className="side-h">Чаты выпусков</h2>
            <nav className="snav" aria-label="Выпуски">
              {list.data?.issues
                .filter((i) => i.chat)
                .map((issue) => (
                  <button
                    key={issue.issue_id}
                    aria-current={
                      params.issueId === issue.issue_id ? "page" : undefined
                    }
                    onClick={() =>
                      navigate(chatPath(company.company_id, issue.issue_id))
                    }
                  >
                    <Icon name={issue.chat?.can_post ? "chat" : "lock"} />
                    {dayLabel(issue.issue_date)}
                    {issue.chat?.can_post ? (
                      <span className="live">
                        {issue.issue_date === me.today ? "Сегодня" : "Доступен"}
                      </span>
                    ) : (
                      <span className="cnt">Срок истёк</span>
                    )}
                  </button>
                ))}
              {!list.data?.issues.some((i) => i.chat) && (
                <p className="note">Нет выпусков с доступным чатом.</p>
              )}
            </nav>
          </section>
          <DemoPromo placement="left" />
          <details className="reading-guide">
            <summary>Как устроен разбор</summary>
            <p>
              Факт, материал банка и вывод ИИ разделены. Риски и возможности —
              гипотезы, которые стоит проверить.
            </p>
          </details>
          <p className="side-foot">
            Один выпуск — один чат.
            <br />
            Читать и писать можно 72 часа с создания чата.
          </p>
        </aside>
        <Outlet context={company} />
      </div>
    </div>
  );
}
