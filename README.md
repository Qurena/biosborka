# Альфа-Хак: backend

Первый технический этап: FastAPI, SQLAlchemy 2, psycopg 3, PostgreSQL 17 и расширение
pgvector. Python — **3.12**. Docker и Compose отложены по договорённости.
Парсера, embeddings, векторных колонок и подключений к LLM/AI-сервисам нет.

Конечный MVP — персонализированная бизнес-аналитика для руководителей:
контекст компании → Top-5 новостей → интерпретация с отдельной аналитикой
банка → дайджест и автоматически созданный чат. Пока реализована только
инфраструктура, а не вся продуктовая фаза 1.

Требования и границы модулей: [актуальный контекст](PROJECT_CONTEXT.md).
Проверенные отличия исходного handoff: [отчёт сверки](docs/context-review.md).
Сторонние компоненты и данные: [THIRD_PARTY_NOTICES](THIRD_PARTY_NOTICES.md).

**Для команды:** [пошаговая инструкция по запуску, запросам к API и тестам](docs/team-guide.md).
В ней есть первый запуск другого участника, проверка через Swagger/curl,
необязательные демонстрационные записи и разбор результатов pytest.

## Быстрый запуск на уже настроенном компьютере

Всё работает **локально на вашем Mac**. `alpha_hack` — название базы и её
пользователя, а не сервер Альфа-Банка. Внешних подключений к банку нет.

- PostgreSQL 17: `localhost:5433`.
- База приложения: `alpha_hack`, таблицы `news` и `users`.
- Отдельная база тестов: `alpha_hack_test`.
- API: <http://127.0.0.1:8000/docs>.

Если первоначальная настройка уже выполнена, достаточно:

```bash
brew services start postgresql@17
uv run alembic upgrade head
uv run uvicorn app.main:app --reload
```

Пароль уже записан в локальном `.env`. Не копируйте поверх него
`.env.example`: в шаблоне вместо пароля находится заглушка `change-me`.

## 1. Python и зависимости

Откройте терминал в корне проекта. Для установки зависимостей используется
[uv](https://docs.astral.sh/uv/getting-started/installation/):

```bash
uv python install 3.12
uv sync --locked
```

`uv` создаст локальное окружение `.venv`. Активация не нужна: команды ниже
запускаются через `uv run`. `uv.lock` фиксирует версии зависимостей.
Не добавляйте `.env` в Git. Скрипт настройки ниже создаст его автоматически.

## 2. PostgreSQL 17 без Docker

PostgreSQL — отдельная программа, работающая в фоне. `psql` — только клиент
для отправки ей команд. Поэтому `psql --version` может показывать 17, а
`SHOW server_version` — 14: клиент подключился к старому серверу.

Для этого проекта используем PostgreSQL 17 на порту **5433**. Старый сервер
PostgreSQL 14 может продолжать работать на 5432; его данные не удаляются.

На macOS с Homebrew:

```bash
brew install postgresql@17 pgvector
echo "port = '5433'" >> "$(brew --prefix)/var/postgresql@17/postgresql.auto.conf"
brew services restart postgresql@17
export PATH="$(brew --prefix postgresql@17)/bin:$PATH"
psql -h localhost -p 5433 -d postgres -c 'SHOW server_version;'
```

Эти команды нужны при первоначальной настройке. Если сервер уже настроен,
повторно устанавливать его и менять порт не нужно. Последняя команда должна
показать **17.x** — это версия сервера, с которым мы действительно работаем.

Теперь создайте базы автоматически, из обычного терминала в корне проекта:

```bash
uv run python scripts/setup_local_db.py
uv run alembic upgrade head
```

Скрипт рассчитан на локальный Homebrew PostgreSQL 17. Для первоначальной
настройки он подключается под вашим пользователем macOS с правами
администратора этого локального сервера. Он:

1. Проверяет, что на `localhost:5433` работает PostgreSQL 17.
2. Создаёт пользователя базы `alpha_hack` без прав суперпользователя.
3. Сам генерирует случайный пароль и записывает его в `.env`.
4. Создаёт базу приложения `alpha_hack` и отдельную `alpha_hack_test`.
5. Включает pgvector в обеих базах.

Следующая команда `alembic upgrade head` создаёт таблицы приложения.
Придумывать, копировать или присылать пароль не требуется. `.env.example` —
только образец формата; приложение читает настоящий `.env`.
При повторном запуске скрипт использует пароль из `.env` и сохраняет данные.

В прежней ручной инструкции `CREATE ROLE` создавал пользователя базы,
`\password` задавал придуманный вами пароль, `CREATE DATABASE` создавал базы,
`\connect` переключал подключение, а `CREATE EXTENSION` включал pgvector.
Теперь эти действия выполняет скрипт, вводить их вручную не нужно.

Проверить результат в терминале:

```bash
psql -h localhost -p 5433 -d alpha_hack -c 'SHOW server_version;'
psql -h localhost -p 5433 -d alpha_hack -c '\dt'
```

Ожидаются версия 17.x и таблицы `news`, `users`, `alembic_version`.
Последняя — служебная таблица Alembic с номером применённой миграции.
Подключение без `-p 5433` может снова привести в PostgreSQL 14 на порту 5432.

Переменные окружения имеют приоритет над `.env`. Если ранее экспортировали
старые URL в терминале, сбросьте их перед запуском:

```bash
unset DATABASE_URL TEST_DATABASE_URL
```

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
с pgvector. Скрипт настройки уже создаёт её и записывает `TEST_DATABASE_URL`
в `.env`; вручную редактировать пароль не нужно.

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
scripts/            # автоматическая подготовка локальных баз и .env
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
Регистрация и настоящие push не входят в MVP. Docker отложен только для
текущего локального этапа: официальный кейс требует его для финальной сдачи.
