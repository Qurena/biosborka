# Windows: первый запуск и разработка без Docker

Дата: 22 октября 2026 года. Инструкция основана на текущем коде и официальных
инструкциях установки. На Windows в этой сессии не выполнялась; фактически
проект проверялся на macOS с PostgreSQL 17. Не обещает установку без настройки
инструментов: сложный отдельный шаг — pgvector.

## 1. Что запускается

На компьютере коллеги будут свои PostgreSQL, базы и `.env`, независимо от
Mac автора. `localhost` не обращается к компьютеру автора.

- PostgreSQL — служба Windows, для этой инструкции выбираем порт **5433**.
- FastAPI — отдельный процесс Python на **8000**.
- Парсер — разовый процесс либо отдельный планировщик; API его не запускает.
- Импорт CSV и миграции — отдельные команды подготовки, не постоянные процессы.

`scripts/setup_local_db.py` предназначен для Homebrew/macOS. На Windows его
не запускать: он предполагает локального администратора с именем пользователя ОС.

## 2. Получить актуальные файлы

Изменения автора должны сначала попасть в GitHub. Локальные исправления и
новые документы не появятся у коллеги до commit/push автора.
Для нового клонирования в PowerShell, при установленном Git:

```powershell
git clone --branch feature/task-1 https://github.com/koskirillal/alfahackaton.git
cd alfahackaton
```

Если копия уже есть, сначала сохранить свои изменения и проверить `git status`.
Для чистой рабочей папки:

```powershell
git switch feature/task-1
git pull --ff-only origin feature/task-1
```

## 3. Python и библиотеки

Установить uv, затем открыть новый PowerShell:

```powershell
winget install --id=astral-sh.uv -e
```

Источник: [официальная установка uv](https://docs.astral.sh/uv/getting-started/installation/).
В корне проекта:

```powershell
uv python install 3.12
uv sync --locked
uv run pytest -m "not integration" -q
```

Для этой группы тестов PostgreSQL ещё не требуется. Запускать/активировать
`.venv\Scripts\Activate.ps1` не нужно: `uv run` сам использует окружение.
Docker-тесты при отсутствии CLI будут отмечены skipped.

## 4. PostgreSQL 17

Установить **17.x x64**, не другую major-версию, через
[официальную страницу Windows PostgreSQL](https://www.postgresql.org/download/windows/).
Выбрать компоненты Server и Command Line Tools. В установщике:

- сохранить у себя пароль администратора `postgres`;
- задать свободный порт `5433` для соответствия примерам;
- запомнить каталог установки, обычно `C:\Program Files\PostgreSQL\17`.

Это пароль администратора локальной БД, не пароль GitHub или Windows.
Для уже установленного сервера можно оставить его порт, но заменить **все**
упоминания 5433 ниже и обе строки URL в `.env` на фактический порт.

В обычном PowerShell задать путь к утилитам на время текущего терминала:

```powershell
$env:Path = "C:\Program Files\PostgreSQL\17\bin;" + $env:Path
pg_isready -h localhost -p 5433
psql -h localhost -p 5433 -U postgres -d postgres -c "SHOW server_version;"
```

Ожидаются `accepting connections` и сервер 17.x. Если службы нет в работе:
найти её через `Get-Service *postgres*` и запустить именно службу 17 через
Windows Services либо `Start-Service ИМЯ_СЛУЖБЫ` в PowerShell администратора.

## 5. pgvector: отдельная установка

`pip install pgvector` не устанавливает серверное расширение PostgreSQL.
`CREATE EXTENSION` тоже не скачивает его: нужные файлы должны быть установлены
в каталог PostgreSQL 17. Даже без embeddings миграция `0001` включает расширение.

[Официальная инструкция pgvector для Windows](https://github.com/pgvector/pgvector#windows)
требует поддержки C++ в Visual Studio и **x64 Native Tools Command Prompt**,
запущенный администратором. В Build Tools/Visual Studio нужны C++ build tools
и Windows SDK. Следующие команды — **cmd этого инструмента, не PowerShell**:

```bat
set "PGROOT=C:\Program Files\PostgreSQL\17"
cd /d "%TEMP%"
git clone --branch v0.8.7 https://github.com/pgvector/pgvector.git pgvector-alpha-hack
cd pgvector-alpha-hack
nmake /F Makefile.win
nmake /F Makefile.win install
```

Если каталог уже существует, не клонировать поверх него повторно. Проверить
результат обеих nmake-команд. Путь PGROOT должен указывать на установленный 17.
Ошибки отсутствия `nmake`, заголовков или SDK исправляются установкой/выбором
инструментов, не удалением строки CREATE EXTENSION из миграции.

Проверка из обычного PowerShell с путём psql из шага 4:

```powershell
psql -h localhost -p 5433 -U postgres -d postgres -c "SELECT name, default_version FROM pg_available_extensions WHERE name='vector';"
```

Должна появиться строка `vector`. Здесь проверяется доступность установки;
в каждой проектной БД расширение включим следующим шагом.

## 6. Пользователь приложения и две базы

Открыть интерактивную консоль PostgreSQL:

```powershell
psql -h localhost -p 5433 -U postgres -d postgres
```

Внутри `psql` выполнить один раз:

```sql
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

После `\password alpha_hack` придумать и дважды ввести отдельный пароль
пользователя приложения. Символы при вводе могут не отображаться.
Это не повторное требование административного пароля из установщика.
Уже существующие базы/роль не удалять ради повторного запуска.

## 7. Локальный .env

В редакторе создать `.env` в корне проекта, не `.env.txt`:

```dotenv
DATABASE_URL=postgresql+psycopg://alpha_hack:YOUR_PASSWORD@localhost:5433/alpha_hack
TEST_DATABASE_URL=postgresql+psycopg://alpha_hack:YOUR_PASSWORD@localhost:5433/alpha_hack_test
APP_ENV=development
```

YOUR_PASSWORD заменить паролем `alpha_hack` из шага 6. Спецсимволы в URL
требуют percent-encoding. POSTGRES_PASSWORD для нативного запуска не нужен:
эта переменная используется только Docker Compose.
Свой `.env` не отправлять другим и не коммитить.

В каждом новом PowerShell работать из корня репозитория. Переменные,
экспортированные в shell, имеют приоритет над `.env`; старые значения можно
сбросить через `Remove-Item Env:DATABASE_URL -ErrorAction SilentlyContinue`
и аналогично для TEST_DATABASE_URL.

## 8. Таблицы, новости и демопользователи

```powershell
uv run alembic upgrade head
uv run python -m app.parser.ingest
```

Ожидается версия миграций `0003`, сбор из двух источников и вывод числа
вставок. Для повторного запуска таблицы не удалять: URL защищены от дублей.

Компании/платежи требуют отдельного внешнего каталога **03_CLEANED_CSV**.
Путь ниже заменить реальным, кавычки сохранять при пробелах:

```powershell
uv run python -m app.data_import.csv_import --dir "C:\Data\Alfa_Hack_full_handoff\03_CLEANED_CSV"
uv run python -m app.data_import.demo_users
```

Не использовать `02_ORIGINALS`: там карантинный ID. Данные не входят в Git.
Без них API и сбор новостей работают, но демопрофили компаний не создадутся.

## 9. Постоянный запуск: два терминала

В первом PowerShell из корня проекта:

```powershell
uv run uvicorn app.main:app --reload
```

Во втором, если нужен периодический сбор:

```powershell
uv run python -m app.parser.scheduler --interval-minutes 360
```

Планировщик сразу собирает новости, затем ждёт 6 часов. Для разовой работы
достаточно `app.parser.ingest`; одновременно оба варианта запускать не нужно.

Открыть <http://127.0.0.1:8000/docs>. В ещё одном терминале:

```powershell
curl.exe -i http://127.0.0.1:8000/health
curl.exe -i "http://127.0.0.1:8000/news?limit=2&offset=0"
curl.exe -i http://127.0.0.1:8000/dev/users
uv run --env-file .env pytest -q -rs
uv run ruff check .
```

Тесты не требуют работающего Uvicorn, но интеграция требует PostgreSQL и
отдельный TEST_DATABASE_URL. Полный CSV-тест дополнительно включается так:

```powershell
$env:CLEANED_CSV_DIR = "C:\Data\Alfa_Hack_full_handoff\03_CLEANED_CSV"
uv run --env-file .env pytest -q -rs
```

Для остановки API и планировщика нажать Ctrl+C в соответствующих терминалах.
Для остановки PostgreSQL использовать Windows Services; данные сохраняются.

## 10. Файлы, которые должен читать агент коллеги

1. `AGENTS.md` — правила и текущий контракт.
2. `PROJECT_CONTEXT.md` — продукт, реализованные части и ограничения.
3. Этот файл — точный путь Windows без Homebrew/Docker.
4. `README.md` и `docs/team-guide.md` — команды и проверка API.
5. `docs/verification-2026-10-22.md` — последнее выполненное тестирование и задачи.
6. По модулю: `docs/parser-sources.md`, `docs/parser-handoff.md`,
   `docs/data-import.md`; до импорта — `docs/reference/DATA_CLEANING_REPORT.md`.
7. Соответствующий исходный код и тесты. При несовпадении документа и кода
   проверить фактическую реализацию, не возвращать удалённые поля автоматически.

Агенту: сначала определить установленные инструменты и состояние Git.
Работать в собственной ветке от актуального интегрированного состояния.
Не переписывать применённые миграции и не подключаться к Mac автора через
localhost. Не утверждать успешный запуск Windows до выполнения команд на Windows.
