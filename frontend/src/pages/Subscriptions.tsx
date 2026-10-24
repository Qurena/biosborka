import { useIssue } from "../hooks";
import { useCompany } from "../components/Shell";
import { SourceSubscribe } from "../components/NewsTools";
import { Icon } from "../components/Icon";
import { ErrorState, Loading, SourceLink } from "../components/Shared";
import { BankContext } from "../components/BankContext";

export function Subscriptions() {
  const company = useCompany();
  const query = useIssue(company);
  const sources = [
    ...new Set(query.data?.delivery?.items.map((item) => item.source) || []),
  ];
  return (
    <main className="d-main">
      <div className="d-col">
        <header className="hero">
          <p className="hero-date">Настройте информационный фокус</p>
          <h1 className="hero-h">Источники и подписки</h1>
          <p className="hero-sub">
            Подписывайтесь на источники прямо в карточках или здесь.
          </p>
        </header>
        <div className="library-note">
          <Icon name="info" />
          <p>
            Подписки сохраняются в этом браузере. Они пока не влияют на подборку
            и не запускают уведомления.
          </p>
        </div>
        {query.isPending ? (
          <Loading />
        ) : query.error ? (
          <ErrorState error={query.error} />
        ) : (
          sources.map((source) => (
            <section className="source-setting" key={source}>
              <span className="source-avatar">
                <Icon name="news" />
              </span>
              <div>
                <h2>{source}</h2>
                <p>Внешний источник · пример из текущего выпуска</p>
                <SourceLink
                  url={
                    query.data!.delivery!.items.find(
                      (item) => item.source === source,
                    )!.url
                  }
                >
                  Пример публикации
                </SourceLink>
              </div>
              <SourceSubscribe source={source} />
            </section>
          ))
        )}
        <BankContext />
      </div>
    </main>
  );
}
