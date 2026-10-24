import { useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useNavigate } from "react-router-dom";
import { api } from "../api";
import { config } from "../config";
import { roleNames, errorText } from "../lib/format";
import { Logo, ErrorState, Loading } from "../components/Shared";
import { companyPath } from "../components/Shell";

export function Login() {
  const profiles = useQuery({
    queryKey: ["demo-profiles"],
    queryFn: ({ signal }) => api.profiles(signal),
    retry: false,
  });
  const [selected, setSelected] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const client = useQueryClient();
  const navigate = useNavigate();
  async function login() {
    setBusy(true);
    setError(null);
    try {
      await client.cancelQueries();
      client.clear();
      await api.login(selected);
      const me = await api.me();
      client.setQueryData(["session"], me);
      navigate(`${companyPath(me.companies[0].company_id)}/digest`, {
        replace: true,
      });
    } catch (e) {
      setError(e);
    } finally {
      setBusy(false);
    }
  }
  return (
    <main className="lg">
      <section className="lg-brand">
        <Logo inverse />
        <div className="lg-pitch">
          <p className="eyebrow">БИЗНЕС-ДАЙДЖЕСТ</p>
          <h2>
            Важное.
            <br />
            Для вашего
            <br />
            бизнеса.
          </h2>
          <p>
            Новости, которые могут повлиять на вашу компанию. Коротко, с
            источниками и разбором ИИ.
          </p>
          <div className="login-features">
            <span>До 5 новостей в выпуске</span>
            <span>С учётом вашей роли</span>
            <span>Обсуждение в одном чате</span>
          </div>
        </div>
        <p className="lg-foot">Альфа-Банк · Прототип бизнес-дайджеста</p>
      </section>
      <section className="lg-main">
        <form
          className="lg-form"
          onSubmit={(e) => {
            e.preventDefault();
            void login();
          }}
        >
          <p className="eyebrow muted">АЛЬФА-БИЗНЕС</p>
          <h1 className="lg-h">Выберите демопрофиль</h1>
          <p className="lg-sub">
            {config.mode === "mock"
              ? "Синтетические данные для знакомства с интерфейсом."
              : "Доступны только подготовленные профили. Регистрация не требуется."}
          </p>
          {profiles.isPending ? (
            <Loading title="Загружаем профили…" />
          ) : profiles.error ? (
            <ErrorState
              error={profiles.error}
              retry={() => void profiles.refetch()}
            />
          ) : (
            <fieldset className="profiles">
              <legend className="sr-only">Демопрофили</legend>
              {profiles.data.profiles.map((profile) => (
                <label
                  className={`profile-option ${selected === profile.user_id ? "selected" : ""}`}
                  key={profile.user_id}
                >
                  <input
                    type="radio"
                    name="profile"
                    value={profile.user_id}
                    checked={selected === profile.user_id}
                    onChange={() => setSelected(profile.user_id)}
                  />
                  <span>
                    <b>{profile.display_name}</b>
                    <small>{profile.company_label}</small>
                    <small>{roleNames[profile.recipient_role]}</small>
                  </span>
                </label>
              ))}
              {!profiles.data.profiles.length && (
                <p>Демопрофили пока не подготовлены.</p>
              )}
            </fieldset>
          )}
          {error != null && (
            <p className="form-error" role="alert">
              {errorText(error)}
            </p>
          )}
          <button
            className="btn btn-primary btn-lg"
            disabled={!selected || busy || profiles.isError}
          >
            {busy ? "Входим…" : "Открыть дайджест"}
          </button>
          <div className="lg-alt">
            <p className="note">
              Демонстрационный вход. У каждого реального профиля — одна компания
              и роль, назначенная сервером.
            </p>
          </div>
        </form>
      </section>
    </main>
  );
}
