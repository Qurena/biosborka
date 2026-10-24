# Бизнес-дайджест

React 18, TypeScript strict, Vite, React Router 6, TanStack Query, обычный CSS.
Четыре экрана: демопрофиль, дайджест, чат выпуска и сводка сохранённых выпусков.

## Локальный mock в PowerShell

Из корня проекта:

```powershell
# На этом ноутбуке Node установлен локально. Если node уже в PATH, строку пропустите.
$env:Path = "$env:LOCALAPPDATA\alfahackaton\node-v24.22.1-win-x64;" + $env:Path
cd frontend
npm.cmd ci
$env:VITE_API_MODE = "mock"
$env:VITE_DEV_PANEL = "true"
npm.cmd run dev
```

Открыть http://127.0.0.1:5173. API, БД и LLM для mock не нужны.
Остановить frontend — Ctrl+C в этом терминале. Состояние примера хранится
в sessionStorage этой вкладки; в интерфейсе постоянно видна метка MOCK.
Первый синтетический профиль демонстрирует несколько компаний; другие — одну.
Переключатель сценариев и панель публичных DTO существуют только в development.

## HTTP

Нужны API с миграцией 0004 и отдельный worker. Подробная последовательность:
[Проверка и запуск интерфейса](../docs/ui-end-to-end-check.md). В frontend-терминале:

```powershell
$env:VITE_API_MODE = "http"
$env:VITE_DEV_PANEL = "false"
$env:VITE_BACKEND_URL = "http://127.0.0.1:8000"
npm.cmd run dev
```

Vite сохраняет `/api/v1`, проксируя `/api/`. Разрешённый сервером Origin должен
совпадать с адресом frontend. В HTTP нет fallback на mock. Сессия — httpOnly
cookie, браузер не получает ML-ключи или приватный snapshot.

## Проверки

```powershell
npm.cmd run typecheck
npm.cmd run lint
npm.cmd test
npm.cmd run build
npm.cmd exec playwright install chromium
npm.cmd run test:e2e
```

Playwright сам временно запускает frontend на 5175/5176 и останавливает его.
Тесты HTTP здесь перехватывают ответы; настоящие серверные контракты отдельно
проверяются TestClient и PostgreSQL в `tests/test_digest_integration.py`.
Скриншоты 1440×900 сохраняются в `docs/frontend/screenshots/`.

Production: `npm run build`, результат `dist/`; `VITE_*` задаются при сборке.
Для контейнера подготовлены Dockerfile и nginx SPA fallback. Docker-сборка
на этом ноутбуке не выполнялась. `npm audit` сообщает о двух moderate advisories
в цепочке React Router; принудительное обновление зависимостей не выполнялось.
