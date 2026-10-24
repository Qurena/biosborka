import { useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useNavigate } from "react-router-dom";
import { api } from "../api";
import { errorText } from "../lib/format";
import { Logo } from "../components/Shared";
import { Icon } from "../components/Icon";
import { companyPath } from "../components/Shell";
import { config } from "../config";
import { roleNames } from "../lib/format";

// Demonstration only: no real password auth or production ACL is added here.
const DEMO_LOGIN = config.mode === "mock" ? "e.kravtsova" : "demo";
const DEMO_PASSWORD = "demo-2026";

export function Login() {
  const [username, setUsername] = useState(DEMO_LOGIN);
  const [password, setPassword] = useState(DEMO_PASSWORD);
  const [showPassword, setShowPassword] = useState(false);
  const [busy, setBusy] = useState(false);
  const [selected, setSelected] = useState("");
  const [error, setError] = useState<string | null>(null);
  const client = useQueryClient();
  const navigate = useNavigate();
  const profiles = useQuery({
    queryKey: ["demo-profiles"],
    queryFn: ({ signal }) => api.profiles(signal),
    retry: false,
  });

  async function login() {
    setError(null);
    if (username.trim() !== DEMO_LOGIN || password !== DEMO_PASSWORD) {
      setError(
        `Для демонстрационного входа: ${DEMO_LOGIN} / ${DEMO_PASSWORD}.`,
      );
      return;
    }
    const profile =
      profiles.data?.profiles.find((profile) => profile.user_id === selected) ||
      profiles.data?.profiles[0];
    if (!profile) {
      setError("Демонстрационный профиль ещё не загружен. Попробуйте снова.");
      return;
    }
    setBusy(true);
    try {
      await client.cancelQueries();
      client.clear();
      await api.login(profile.user_id);
      const me = await api.me();
      client.setQueryData(["session"], me);
      navigate(`${companyPath(me.companies[0].company_id)}/home`, {
        replace: true,
      });
    } catch (e) {
      setError(errorText(e));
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
            Ваш бизнес.
            <br />
            Ваши новости.
          </h2>
          <p className="login-description">
            Новости, которые напрямую влияют на ваш бизнес. Умный отбор, краткая
            выжимка и ИИ‑анализ последствий.
          </p>
          <div className="login-features">
            <span>
              <strong>Фокус на главном</strong>
            </span>
            <span>
              <strong>Индивидуальный фильтр</strong>
            </span>
            <span>
              <strong>Личный ИИ-эксперт</strong>
            </span>
          </div>
        </div>
        <p className="lg-foot">Альфа-Банк · Прототип бизнес-дайджеста</p>
      </section>
      <section className="lg-main">
        <form
          className="lg-form login-form"
          onSubmit={(e) => {
            e.preventDefault();
            void login();
          }}
        >
          <p className="eyebrow muted">АЛЬФА-БИЗНЕС</p>
          <h1 className="lg-h">Вход в Альфа-Бизнес</h1>
          <p className="lg-sub">Все ваши компании — в одном аккаунте.</p>
          <div className="login-fields">
            <label className="fld" htmlFor="demo-login">
              Логин
              <input
                id="demo-login"
                name="username"
                autoComplete="username"
                value={username}
                onChange={(e) => setUsername(e.target.value)}
                spellCheck={false}
                disabled={busy}
                required
              />
            </label>
            <div className="fld">
              <label htmlFor="demo-password">Пароль</label>
              <span className="password-wrap">
                <input
                  id="demo-password"
                  name="password"
                  autoComplete="current-password"
                  type={showPassword ? "text" : "password"}
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  disabled={busy}
                  required
                />
                <button
                  className="password-toggle"
                  type="button"
                  aria-label={
                    showPassword ? "Скрыть пароль" : "Показать пароль"
                  }
                  aria-pressed={showPassword}
                  onClick={() => setShowPassword(!showPassword)}
                >
                  <Icon name={showPassword ? "eyeOff" : "eye"} size={21} />
                </button>
              </span>
            </div>
          </div>
          {(error || profiles.error) && (
            <p className="form-error" role="alert">
              {error || errorText(profiles.error)}
            </p>
          )}
          <button
            className="btn btn-primary btn-lg"
            type="submit"
            disabled={
              busy ||
              !username.trim() ||
              !password ||
              profiles.isPending ||
              profiles.isError
            }
          >
            {busy ? "Входим…" : "Войти"}
          </button>
          <p className="login-demo-note">
            Демонстрационный вход. Данные уже заполнены — можно сразу войти.
          </p>
          <details className="demo-profile-switcher">
            <summary>Сменить демопрофиль</summary>
            <label className="fld">
              Демопрофиль
              <select
                aria-label="Демопрофиль"
                value={selected || profiles.data?.profiles[0]?.user_id || ""}
                onChange={(e) => setSelected(e.target.value)}
                disabled={busy}
              >
                {profiles.data?.profiles.map((profile) => (
                  <option key={profile.user_id} value={profile.user_id}>
                    {profile.display_name} · {profile.company_label} ·{" "}
                    {roleNames[profile.recipient_role]}
                  </option>
                ))}
              </select>
            </label>
          </details>
          {profiles.isError && (
            <button
              type="button"
              className="btn btn-ghost"
              onClick={() => void profiles.refetch()}
            >
              Повторить загрузку профилей
            </button>
          )}
          <div className="login-access-note">
            <p>
              <b>Доступные компании — в одном меню</b>
              <br />
              Выберите компанию в меню слева.
            </p>
          </div>
        </form>
      </section>
    </main>
  );
}
