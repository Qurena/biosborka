import { useNavigate } from "react-router-dom";
import { useCompany, companyPath } from "../components/Shell";
import { Icon } from "../components/Icon";
import { useSession } from "../Session";
import { usePersonalData } from "../lib/personalStore";

export function BusinessHome() {
  const company = useCompany();
  const { user } = useSession();
  const navigate = useNavigate();
  const data = usePersonalData();
  const count = Object.values(data.saved).filter(
    (entry) =>
      entry.userId === user.user_id &&
      entry.company.company_id === company.company_id,
  ).length;
  return (
    <main className="d-main">
      <div className="d-col business-home">
        <header className="hero">
          <p className="hero-date">Альфа-Бизнес · демонстрационный кабинет</p>
          <h1 className="hero-h">
            Добрый день, {user.full_name.split(" ")[0]}
          </h1>
          <p className="hero-sub">
            {company.short_name} · всё важное для вашей компании
          </p>
        </header>
        <section className="digest-entry">
          <div className="entry-intro">
            <span className="entry-eyebrow">
              <Icon name="spark" size={18} />
              БИЗНЕС-ДАЙДЖЕСТ
            </span>
            <h2>
              Ваш бизнес.
              <br />
              Ваши новости.
            </h2>
          </div>
          <div className="entry-content">
            <p>
              До пяти важных новостей с источниками, разбором ИИ и последствиями
              для вашей компании.
            </p>
            <button
              className="btn btn-primary"
              onClick={() =>
                navigate(`${companyPath(company.company_id)}/digest`)
              }
            >
              Открыть бизнес-дайджест <Icon name="arrow" size={18} />
            </button>
            <small>
              Демонстрационные новости · не инвестиционная рекомендация
            </small>
          </div>
        </section>
        <div className="home-shortcuts">
          <button
            onClick={() => navigate(`${companyPath(company.company_id)}/saved`)}
          >
            <Icon name="bookmark" size={25} />
            <b>Сохранённое</b>
            <span>
              {count
                ? `${count} сохранено для компании`
                : "Важные новости и разборы под рукой"}
            </span>
            <Icon name="arrow" size={18} />
          </button>
          <button
            onClick={() =>
              navigate(`${companyPath(company.company_id)}/sources`)
            }
          >
            <Icon name="bell" size={25} />
            <b>Источники</b>
            <span>Ваши подписки и внешние новости</span>
            <Icon name="arrow" size={18} />
          </button>
        </div>
      </div>
    </main>
  );
}
