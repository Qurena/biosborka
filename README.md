# Альфа-Хак: backend

Первый этап: FastAPI, SQLAlchemy 2, psycopg 3, PostgreSQL 17 и расширение
pgvector. Python — **3.12**. Docker и Compose отложены по договорённости.
Парсера, embeddings, векторных колонок и подключений к LLM/AI-сервисам нет.

## 1. Python и зависимости

Откройте терминал в корне проекта. Для установки зависимостей используется
[uv](https://docs.astral.sh/uv/getting-started/installation/):

```bash
uv python install 3.12
uv sync --locked
cp .env.example .env
```

`uv` создаст локальное окружение `.venv`. Активация не нужна: команды ниже
запускаются через `uv run`. `uv.lock` фиксирует версии зависимостей.
Не добавляйте `.env` в Git.

## 2. PostgreSQL 17 без Docker

Если уже установлен PostgreSQL 14, это другая версия. Не удаляйте его данные.
При параллельном запуске версий используйте разные порты и укажите нужный
порт в `DATABASE_URL`.

На macOS с Homebrew:

```bash
brew install postgresql@17 pgvector
brew services start postgresql@17
export PATH="$(brew --prefix postgresql@17)/bin:$PATH"
psql --version
```

Ожидается клиент версии 17. Подключитесь к локальному серверу под
администратором (после установки Homebrew это обычно ваш пользователь macOS):

```bash
psql -d postgres
```

В консоли `psql` выполните:

```sql
SHOW server_version; -- должна быть версия 17.x
CREATE ROLE alpha_hack LOGIN;
\password alpha_hack
CREATE DATABASE alpha_hack OWNER alpha_hack;
CREATE DATABASE alpha_hack_test OWNER alpha_hack;
\connect alpha_hack
CREATE EXTENSION IF NOT EXISTS vector WITH SCHEMA public;
\connect alpha_hack_test
CREATE EXTENSION IF NOT EXISTS vector WITH SCHEMA public;
\quit
```

`\password` запросит придуманный вами пароль без записи его в SQL-команду.
Роль `alpha_hack` не требует прав суперпользователя. Установку расширения
выполняет администратор заранее; миграция содержит идемпотентный
`CREATE EXTENSION IF NOT EXISTS vector`. Если расширение недоступно, проверьте,
что pgvector установлен именно для PostgreSQL 17. На Linux/Windows установите
PostgreSQL 17 и pgvector по [официальной инструкции](https://github.com/pgvector/pgvector#installation),
затем выполните те же SQL-команды.

В `.env` замените `change-me` на заданный пароль:

```dotenv
DATABASE_URL=postgresql+psycopg://alpha_hack:change-me@localhost:5432/alpha_hack
APP_ENV=development
```

Если пароль содержит `@`, `:`, `/`, `#` и другие специальные символы,
в URL нужна percent-encoding. Переменные окружения имеют приоритет над `.env`.
URL без `+psycopg` не принимается, чтобы случайно не подключить psycopg2.

## 3. Миграции и запуск

```bash
uv run alembic upgrade head
uv run uvicorn app.main:app --reload
```

Откройте <http://127.0.0.1:8000/docs> для интерактивной документации.
Проверка из другого терминала:

```bash
curl -i http://127.0.0.1:8000/health
curl 'http://127.0.0.1:8000/news?limit=20&offset=0'
curl 'http://127.0.0.1:8000/dev/users?limit=20&offset=0'
```

| Endpoint | Ответ |
| --- | --- |
| `GET /health` | `200 {"status":"ok","database":"ok"}` после `SELECT 1`; `503` при ошибке БД |
| `GET /news` | Массив новостей, сначала новые; при равной дате сортировка по UUID |
| `GET /dev/users` | Массив синтетических пользователей; `404` в `APP_ENV=production` |

Параметры списков: `limit` от 1 до 100 (по умолчанию 20), `offset` от 0.
Пустая БД возвращает `[]`. Данные автоматически не загружаются.
При ошибке БД списки также возвращают `503` без деталей SQL и паролей.
`/health` проверяет доступность БД, а не состояние миграций.
Авторизации пока нет: этот каркас предназначен для локальной разработки.

Создание следующей миграции:

```bash
uv run alembic revision --autogenerate -m "describe change"
uv run alembic upgrade head
```

Откат начальной миграции **удаляет таблицы и их данные**:

```bash
uv run alembic downgrade base
```

Расширение pgvector при откате сохраняется, поскольку его могут использовать
другие схемы. Приложение не создаёт таблицы при старте: схема меняется Alembic.

## 4. Тесты

Быстрые тесты API и конфигурации не требуют установленной БД:

```bash
uv run pytest -m 'not integration'
uv run ruff check .
uv run ruff format --check .
```

Тесты моделей и миграций используют **настоящий PostgreSQL 17**, JSONB,
TIMESTAMPTZ и ограничения БД. Для них нужна отдельная БД `alpha_hack_test`
с pgvector (создана выше). Задайте в `.env`:

```dotenv
TEST_DATABASE_URL=postgresql+psycopg://alpha_hack:change-me@localhost:5432/alpha_hack_test
```

Загрузите `.env` для pytest; `--env-file` читает его без `source`:

```bash
uv run --env-file .env pytest
uv run --env-file .env pytest -m integration
```

Без `TEST_DATABASE_URL` интеграционные тесты явно пропускаются. Если URL задан,
но БД недоступна, версия не 17 или pgvector отсутствует, тесты падают.
Тесты создают случайную схему, прогоняют Alembic и удаляют только эту схему
после проверки. Не указывайте рабочую БД: расширение при необходимости
устанавливается на всю тестовую БД. Не используется SQLite и нет неявного
перехода на `DATABASE_URL`.

## Структура и договорённости

```text
app/
  main.py           # FastAPI и health
  config.py         # переменные окружения
  api/              # news, users, схемы ответов
  db/               # модели и сессии SQLAlchemy
migrations/         # Alembic
tests/              # API, конфигурация, интеграция с PostgreSQL
docs/               # отложенные задачи
```

`news`: UUID, title, text, source, уникальный URL, published_at/fetched_at
(TIMESTAMPTZ), content_kind (`summary`/`fulltext`), raw_metadata (JSONB).
`users`: UUID, synthetic_company_id (строковый внешний идентификатор),
display_name, role, context (JSONB). Все поля NOT NULL.
UUID генерируется SQLAlchemy; fetched_at — сервером БД. По умолчанию
content_kind=`summary`, JSONB-поля — `{}` при вставке через ORM.
При прямом SQL укажите UUID и content_kind явно.

Планы RSS и границы следующего этапа — в [docs/next-stage.md](docs/next-stage.md).
Папки parser/vector/agents, seed и Docker-файлы пока не создаются.
