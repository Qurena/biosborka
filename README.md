# Альфа-Хак: backend

Первый технический этап: FastAPI, SQLAlchemy 2, psycopg 3, PostgreSQL 17 и расширение
pgvector. Python — **3.12**. Весь стек (база, миграции, API, сбор новостей) запускается через Docker Compose (раздел 2).
Есть парсеры «Коммерсанта» и «Ведомостей» с записью в БД ([docs/parser-sources.md](docs/parser-sources.md)).
Embeddings, векторных колонок и подключений к LLM/AI-сервисам нет.

> **Для жюри:** пошаговая инструкция запуска через Docker, проверки API, демо-данных и тестов —
> [docs/jury-guide.md](docs/jury-guide.md). Одна команда: `cp .env.example .env && docker compose up -d --build`,
> затем <http://127.0.0.1:8000/docs>.

Конечный MVP — персонализированная бизнес-аналитика для руководителей:
контекст компании → Top-5 новостей → интерпретация с отдельной аналитикой
банка → дайджест и автоматически созданный чат. Пока реализована только
инфраструктура, а не вся продуктовая фаза 1.

Требования и границы модулей: [актуальный контекст](PROJECT_CONTEXT.md).
Проверенные отличия исходного handoff: [отчёт сверки](docs/context-review.md).
Сторонние компоненты и данные: [THIRD_PARTY_NOTICES](THIRD_PARTY_NOTICES.md).
Коллеге, который пишет RSS-функцию: [актуальный контракт парсера](docs/parser-handoff.md).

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

## 2. PostgreSQL 17 в Docker (рекомендуется, Windows/macOS/Linux)

Docker Compose поднимает PostgreSQL 17 с pgvector (`pgvector/pgvector:pg17`) на
`127.0.0.1:5433`, создаёт базы `alpha_hack` и `alpha_hack_test` и включает расширение.
Нужен только запущенный Docker Desktop. Установка PostgreSQL в систему не требуется.
Контейнер предназначен для **локальной разработки**: пользователь `alpha_hack` в нём —
суперпользователь, порт доступен только с вашего компьютера.

1. Создайте `.env` из шаблона и **замените `change-me` одним и тем же паролем** в трёх
   местах (`POSTGRES_PASSWORD`, `DATABASE_URL`, `TEST_DATABASE_URL`). Файл `.env`
   в Git не попадает.

   ```bash
   cp .env.example .env
   ```

2. Запустите. Пароль в `.env` должен быть без спецсимволов URL (подойдут буквы и цифры).

   ```bash
   docker compose up -d postgres      # только база, статус healthy через несколько секунд
   docker compose up -d --build       # всё целиком: база, миграции, API и сбор новостей
   docker compose ps
   ```

   Сервисы: `postgres` (PostgreSQL 17 + pgvector, `localhost:5433`), `migrate` (один раз
   выполняет `alembic upgrade head` и завершается), `api` (<http://127.0.0.1:8000/docs>),
   `ingest` (планировщик парсеров: сразу при старте и затем раз в
   `INGEST_INTERVAL_MINUTES`, по умолчанию 360). Образ приложения не содержит `.env`,
   тестов и данных. Журнал сбора: `docker compose logs -f ingest`.

3. Примените миграции и запустите тесты вместе с интеграционными:

   ```bash
   uv run alembic upgrade head
   uv run pytest
   ```

   Интеграционные тесты читают `TEST_DATABASE_URL` из окружения, а не из `.env`. Если они
   пропущены (`skipped`), экспортируйте переменную перед `pytest`:

   ```bash
   export TEST_DATABASE_URL='postgresql+psycopg://alpha_hack:ВАШ_ПАРОЛЬ@localhost:5433/alpha_hack_test'
   ```

4. Соберите новости и запишите их в БД (повторный запуск ничего не дублирует; при запуске
   всех сервисов это делает контейнер `ingest`, вручную — так):

   ```bash
   uv run python -m app.parser.ingest
   ```

5. Импортируйте очищенные данные компаний и создайте демо-пользователей. Каталог
   `03_CLEANED_CSV` лежит вне Git (внешний пакет `Alfa_Hack_full_handoff`); подробности —
   в [docs/data-import.md](docs/data-import.md):

   ```bash
   uv run python -m app.data_import.csv_import --dir /путь/к/03_CLEANED_CSV
   uv run python -m app.data_import.demo_users
   ```

Полезные команды: `docker compose stop` — остановить, `docker compose down` — удалить
контейнер (данные сохраняются в томе `postgres_data`), `docker compose down -v` —
удалить **вместе с данными**, `docker compose logs postgres` — журнал.
Скрипты из `docker/postgres/init/` выполняются только при создании пустого тома.
Если порт 5433 занят, измените его в `docker-compose.yml` и в URL в `.env`.

## 2б. PostgreSQL 17 без Docker (macOS, Homebrew)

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

## Архитектура

Целевая схема продукта и то, что из неё реализовано (отмечено в схеме). Подробности по каждому
модулю — в [docs/parser-sources.md](docs/parser-sources.md) и [docs/data-import.md](docs/data-import.md);
требования кейса и статус — в [docs/case-requirements.md](docs/case-requirements.md).

```text
 ВНЕШНИЕ ИСТОЧНИКИ                      РЕАЛИЗОВАНО (в репозитории)
┌──────────────────────────┐
│ Коммерсантъ  (RSS)       │──┐      ┌──────────────────────────────────────┐
│ Ведомости (RSS + статьи) │──┴────► │ app/parser: парсеры без AI,          │
└──────────────────────────┘         │ планировщик (раз в 6 часов)          │
                                     └───────────────────┬──────────────────┘
┌──────────────────────────┐                             ▼
│ Очищенные CSV банка      │──────► app/data_import ──► ┌─────────────────────────────┐
│ (sample_data/ для жюри)  │        (+ демо-польз.)     │ PostgreSQL 17 + pgvector    │
└──────────────────────────┘                            │ news, users, companies,     │
                                                        │ payments,                   │
                                                        │ person_company_links        │
                                                        └──────────────┬──────────────┘
                                                                       ▼
                                                        ┌─────────────────────────────┐
                                                        │ app/api (FastAPI)           │
                                                        │ /health  /news  /dev/users  │
                                                        └─────────────────────────────┘

 НЕ РЕАЛИЗОВАНО (следующие этапы; подключаются к той же базе)
  ┄ эмбеддинги и отбор Top-5 ┄► агентная логика, RAG, интерпретация, трассировка ┄► интерфейс «Альфа-Бизнеса»
  ┄ аналитика банка (OCR 9 PDF) ┄┘
```

Компоненты репозитория:

| Компонент | Расположение | Назначение |
| --- | --- | --- |
| API | `app/main.py`, `app/api/` | FastAPI: `GET /health`, `GET /news`, `GET /dev/users` (отключён при `APP_ENV=production`), Swagger на `/docs` |
| Модели и сессии | `app/db/`, `migrations/` | SQLAlchemy 2, миграции Alembic `0001`–`0003` |
| Парсеры новостей | `app/parser/` | по одной функции на источник (`kommersant.py`, `vedomosti.py`), общий код в `common.py` и `article.py`, запись `storage.py`, запуск `ingest.py`, расписание `scheduler.py`, выгрузка `export.py` |
| Импорт данных | `app/data_import/` | `csv_import.py` (COPY + ON CONFLICT), `demo_users.py` |
| Docker | `Dockerfile`, `docker-compose.yml`, `docker/` | PostgreSQL, миграции, API, планировщик, сервис `tools` для разовых команд |
| Данные для проверки | `sample_data/`, `scripts/make_sample_data.py` | вымышленные CSV и их генератор |
| Тесты | `tests/` | unit, интеграция с PostgreSQL, Docker-конфигурация, THIRD_PARTY_NOTICES |

Поток данных: парсеры раз в 6 часов читают RSS, из «Ведомостей» дополнительно загружают текст статей
(только абзацы статьи, без рекламы), фильтруют по дате и тематике, убирают дубли по URL и записывают
в `news` (`ON CONFLICT (url) DO NOTHING`). Очищенные CSV загружаются разово командой импорта.
Эмбеддинги, отбор Top-5, агент и интерфейс подключатся к этой же базе; колонка `vector(N)` появится
отдельной миграцией после выбора модели эмбеддингов.

**Безопасность (текущее состояние).** Ключей и секретов в репозитории нет, `.env` и данные в Git не
входят; образ запускается от непривилегированного пользователя, без `.env`, тестов и данных; порты
базы и API открыты только на `127.0.0.1`; тексты ошибок БД не попадают в ответы API и логи; служебный
`/dev/users` отключается через `APP_ENV=production`. Аутентификации нет (демо-профили без регистрации).
Механизмы безопасности AI-компонентов (права доступа, журналирование вызовов инструментов, ограничения
действий) будут описаны вместе с агентом: в приложении пока нет вызовов моделей.

## Переменные окружения

| Переменная | Где читается | Значение по умолчанию | Назначение |
| --- | --- | --- | --- |
| `POSTGRES_PASSWORD` | Docker Compose | нет (обязательна) | Пароль пользователя `alpha_hack` в контейнере PostgreSQL; латиница и цифры |
| `DATABASE_URL` | приложение, Alembic, CLI | нет (обязательна вне Docker) | `postgresql+psycopg://пользователь:пароль@хост:порт/база`; другие драйверы отвергаются. В контейнерах Compose задаётся автоматически (`postgres:5432`) |
| `APP_ENV` | приложение | `development` | `development`, `test` или `production`; в `production` эндпоинт `/dev/users` возвращает 404 |
| `INGEST_INTERVAL_MINUTES` | сервис `ingest`, `app.parser.scheduler` | `360` | Интервал между сборами новостей |
| `DATA_DIR` | сервис `tools` | `./sample_data` | Каталог очищенных CSV, монтируется в контейнер как `/data` (только чтение) |
| `TEST_DATABASE_URL` | только тесты | нет | Отдельная БД для интеграционных тестов (например `.../alpha_hack_test`); без неё они пропускаются |
| `CLEANED_CSV_DIR` | только тесты | нет | Каталог настоящих очищенных CSV для одного теста на полных данных |

Ключи доступа к LLM (общий ключ организаторов) в текущей версии не используются; при их появлении они
должны храниться только в `.env` и описываться здесь.

## Структура и договорённости

```text
app/
  main.py           # FastAPI и health
  config.py         # переменные окружения
  api/              # news, users, схемы ответов
  db/               # модели и сессии SQLAlchemy
  parser/           # парсеры новостей, запись в БД, планировщик, выгрузка
  data_import/      # импорт очищенных CSV и демо-пользователи
migrations/         # Alembic (0001-0003)
tests/              # API, парсеры, импорт, Docker-конфигурация, интеграция с PostgreSQL
docs/               # документация (jury-guide, parser-sources, data-import, hackathon-context)
sample_data/        # вымышленные демонстрационные CSV для проверки без закрытых данных
scripts/            # подготовка локальных баз и .env, генератор sample_data
docker/             # init-скрипт PostgreSQL; Dockerfile и docker-compose.yml в корне
```

`news`: id (UUID), title, text, source, уникальный URL, published_at (TIMESTAMPTZ).
`users`: UUID, synthetic_company_id (строковый внешний идентификатор),
display_name, role, context (JSONB). Все поля NOT NULL.
UUID генерируется SQLAlchemy; `users.context` по умолчанию `{}`.
При прямом SQL укажите UUID явно. Поля `fetched_at`, `content_kind` и
`raw_metadata` исключены решением команды, для существующих БД добавлена
миграция `0002`: `uv run alembic upgrade head`. Она сохраняет основные
данные новостей, но удаляет значения исключённых колонок. Старые значения
не восстанавливаются откатом миграции.

Планы RSS и границы следующего этапа — в [docs/next-stage.md](docs/next-stage.md).
Папки vector/agents пока не создаются; frontend, embeddings, Top-5 и агентная логика не реализованы.
Регистрация и настоящие push не входят в MVP. Docker Compose запускает базу, миграции, API и сбор
новостей; frontend, эмбеддинги, Top-5, генерация инсайтов и полный E2E-сценарий пока не реализованы.
`THIRD_PARTY_NOTICES.md` актуален: [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
