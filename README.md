# Альфа-Хак: backend

Читать и отправлять сообщения в чат выпуска можно все **72 часа с создания чата**,
независимо от смены дня. После истечения срока сервер закрывает доступ по TTL.

25 октября, актуальный выбор: **DeepSeek V4.1 Flash для выпусков и чата**.
[Парное сравнение с Kimi на пяти новых выпусках](docs/chat-deepseek-kimi-comparison-2026-10-25.md):
практически сопоставимая полезность, медиана чата 31,8 против 95,7 с.

25 октября: [принятый ML-вариант, настройки и финальные проверки vlad](docs/release-vlad-2026-10-25.md).

25 октября: [расширен вход генератора и смягчён промпт](docs/broader-pool-and-exploratory-prompt-2026-10-25.md).
Cosine выбирает 30 кандидатов, Mixedbread упорядочивает их, DeepSeek выбирает
пять итоговых новостей. Гипотезы о смежных рынках и новых направлениях разрешены
без действующего контракта. Чат использует сохранённый выпуск и историю.

25 октября: включён frontend из `dasha`, HTTP API дайджестов, очередь и чаты.
Проверенные исправления выбора новости и генерации описаны в
[отчёте прохода интерфейса](docs/ui-end-to-end-check.md). Для запуска frontend
и двух процессов одного worker используется
[Docker-overlay](docs/frontend/RUNBOOK.md#3-docker-overlay--подготовлено-локально-не-исполнялось).
Быстрый запуск после подготовки приватного env, данных и ML-весов:

```sh
docker compose -f docker-compose.yml -f compose.frontend.yaml --profile digest up -d --build api ingest frontend digest-worker digest-followup-worker
```

Интерфейс доступен на `http://127.0.0.1:8080`. Локально Docker не установлен;
контейнерные проверки выполняются в CI. Сравнение реранкеров на всех пяти
профилях, CPU-замеры и выбор `ML_RERANKER=mxbai_base` с
`ML_RERANKER_QUERY_MODE=business` описаны
[в отчёте](docs/reranker-comparison-2026-10-25.md). Существующий приватный env нужно обновить;
ранее сохранённые выпуски не перегенерируются автоматически.

[Сравнение шести генераторов](docs/generator-comparison-2026-10-25.md):
30 реальных дайджестов и 12 ответов чата, оценки содержания, ошибки и время API.

[Проверка связки DeepSeek → Kimi через интерфейс](docs/dual-model-ui-check-2026-10-25.md):
`ALFA_LLM_MODEL` задаёт разбор новостей, `ALFA_LLM_FOLLOWUP_MODEL` — вопросы по
сохранённому выпуску. Без второй переменной обе стадии используют общую модель.

[JSON и свободный текст: парные метрики](docs/followup-format-comparison-2026-10-25.md).
По результатам сравнения чат возвращён к JSON; обязателен текст ответа,
ошибки служебных полей его не блокируют. Некорректные цитаты пропускаются,
при их отсутствии UI показывает источники контекста из сохранённого выпуска.

Для текущей локальной `dasha` на Windows после обновления до `b19a56c`:
[запуск и подключения](docs/windows-local-run.md),
[локальная проверка обновления](docs/verification-2026-10-24-merged-local.md).

Ветка `vlad`: [готовые вызовы ML и JSON для интерфейса](docs/ml-integration-ready.md),
[единый запуск на CPU и через API](docs/unified-pipeline.md).
Профиль компании → RoSBERTa → Mixedbread Reranker → разрешённая LLM → карточки;
уточняющий ответ использует сохранённый выпуск и роль получателя.
Схемы и синтетические JSON-примеры опубликованы для разработки frontend.

Каркас backend: FastAPI, SQLAlchemy 2, psycopg 3, PostgreSQL 17 и pgvector,
Python **3.12**. HTTP-ручки дайджеста, очередь и хранение чатов подключаются
командой backend. Банковские PDF пока не подключены, позиция банка недоступна.
Ветка объединена с `feature/task-1`: парсеры, импорт данных, миграция `0003`
и общий Docker Compose находятся здесь же. Полный backend запускается командами ниже.

[Парсеры и запись в БД](docs/parser-sources.md),
[импорт данных](docs/data-import.md),
[разработка на Windows без Docker](docs/windows-development.md).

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

## Структура и договорённости

```text
app/
  main.py           # FastAPI и health
  config.py         # переменные окружения
  api/              # news, users, схемы ответов
  db/               # модели и сессии SQLAlchemy
  parser/           # RSS, статьи, запись в БД и планировщик
  data_import/      # очищенные CSV и демопользователи
  ml/               # общий pipeline, DTO и уточняющие ответы
migrations/         # Alembic
tests/              # API, конфигурация, интеграция с PostgreSQL
docs/               # отложенные задачи
scripts/            # автоматическая подготовка локальных баз и .env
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
Парсер, импорт и Docker Compose реализованы. Производственные HTTP-ручки
дайджеста, очередь и хранение чатов ещё подключаются. Регистрация и настоящие
push не входят в MVP. ML worker подключается через overlay `compose.ml.yaml`.

## Локальная песочница RAG на Windows

[Единый запуск ML на localhost и сервере](docs/unified-pipeline.md):
`run_pipeline`, конфигурация env, подготовка моделей, проверка API и
CPU-контейнер того же кода. Общий backend Compose и ML overlay объединены;
проверки сборки и запуска находятся в `.github/workflows/integration.yml`.

[Передача ML команде, 23 октября](docs/ml-handoff-2026-10-23.md): конкретный
состав изменений, результаты сравнений, поля карточки, запуск и оставшиеся
задачи. Текущий целевой сценарий — один ежедневный чат с Top-5, без кластеров
и отдельных чатов новостей; сами чаты этим модулем не реализуются.

[Связка ML с backend](docs/ml-backend-integration.md): `python -m app.ml`,
профиль выбранной компании, общий корпус с UUID, CPU/GPU RoSBERTa и генерация
с явной ролью. Есть фактический прогон на 176 новостях и разбор ошибок LLM.
HTTP API дайджеста и производственный векторный индекс пока не подключены.

[Текущие результаты retrieval](docs/selected-company-retrieval.md): четыре
демокомпании, сравнение полного профиля с отраслевым запросом и границы
короткой генерации после поиска.

[Полный корпус и кэши](docs/retriever-candidate-pool-and-cache.md): снято
скрытое отсечение первых 20 новостей, проверен Qwen Embedding 8B Q8,
все пять демопользователей проходят поиск по подготовленным кэшам без Torch.

[Предложение интеграции ML и backend](docs/ml-backend-contract.md): общий
новостной корпус с UUID, профиль группы, версии моделей, JSON Schema,
состояния задач и примеры ответов. Это согласуемый контракт, ещё не новое API.

[Настройка и запуск](docs/rag-sandbox.md): отдельный PostgreSQL с pgvector,
БД `alpha_hack_rag` с реальными RSS-анонсами и независимая `alpha_hack_test`.
Инструменты `scripts/local_rag_db.py` и `scripts/seed_rag_news.py` не меняют
контракт парсера коллеги. Снимки, данные, пароли и двоичные файлы лежат вне Git.

Профиль → Top-5 → дайджест: [эксперименты](docs/rag-experiments.md).
Проверены шесть настоящих компаний и выбранные демороли CEO/CFO.
Вопросов от получателей нет; должности не выводятся из анонимных связей CSV.

[Сравнение RoSBERTa и Qwen Embedding](docs/retriever-model-comparison.md):
семь вариантов фактического профиля, зафиксированная диагностическая разметка,
точные ревизии моделей и воспроизводимые команды.

[Reranker и полный контекст](docs/reranker-research.md): Qwen Reranker,
Embedding 8B Q8, сравнение усечения с полными профилями и разбор качества карточек.
Размер окна Gemma теперь задаётся по измеренному промпту (`--plan-only`),
а не фиксированным default; порядок запуска приведён в отчёте.
