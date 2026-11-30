# Сторонние компоненты, данные, модели и сервисы

Состояние на 25 октября 2026 года (ветка `docker-unify`). Версии Python-пакетов зафиксированы в
`uv.lock`; лицензии взяты из метаданных установленных пакетов (для `uvloop` — из Linux-образа
приложения, на Windows этот пакет не ставится). Документ нужно обновлять при добавлении
зависимостей, моделей, источников или данных.

## Python-пакеты (все из `uv.lock`)

«Прямые» зависимости объявлены в `pyproject.toml`, остальные — транзитивные. Колонка «Группа»:
`runtime` — попадает в Docker-образ приложения (`uv sync --locked --no-dev`), `dev` — только для
разработки и тестов.

### Прямые зависимости

| Пакет | Версия | Лицензия | Группа | Использование |
| --- | --- | --- | --- | --- |
| FastAPI | 0.156.8 | MIT | runtime | HTTP API |
| Uvicorn (`[standard]`) | 0.54.0 | BSD-3-Clause | runtime | Запуск сервера |
| SQLAlchemy | 2.0.55 | MIT | runtime | ORM и SQL |
| psycopg (`[binary]`) | 3.3.6 | LGPL-3.0-only | runtime | PostgreSQL, `COPY` при импорте CSV |
| Alembic | 1.20.0 | MIT | runtime | Миграции |
| pydantic-settings | 2.16.1 | MIT | runtime | Конфигурация |
| python-dotenv | 1.2.4 | BSD-3-Clause | runtime | Локальный `.env` |
| pytest | 9.1.1 | MIT | dev | Тесты |
| HTTPX | 0.28.1 | BSD | dev | Клиент для тестов API |
| Ruff | 0.17.1 | MIT | dev | Проверка и форматирование |
| NumPy | 2.4.6 | BSD-3-Clause AND 0BSD AND MIT AND Zlib AND CC0-1.0 | dev | Тесты ML-контрактов (в ML-образе NumPy входит в `requirements-ml.txt`) |
| jsonschema | 4.26.0 | MIT | dev | Проверка JSON-схем контрактов в тестах |
| openpyxl | 3.1.5 | MIT | dev | Импорт рабочей книги команды (scripts/import_team_master.py) |

`psycopg` распространяется по LGPL-3.0: библиотека используется как зависимость без изменений.

### Транзитивные зависимости

| Пакет | Версия | Лицензия | Группа |
| --- | --- | --- | --- |
| annotated-doc | 0.0.5 | MIT | runtime |
| annotated-types | 0.8.0 | MIT | runtime |
| anyio | 4.15.1 | MIT | runtime |
| click | 8.5.0 | BSD-3-Clause | runtime |
| greenlet | 3.5.6 | MIT AND PSF-2.0 | runtime |
| h11 | 0.16.0 | MIT | runtime |
| httptools | 0.9.0 | MIT | runtime |
| idna | 3.20 | BSD-3-Clause | runtime |
| Mako | 1.4.3 | MIT | runtime |
| MarkupSafe | 3.0.4 | BSD-3-Clause | runtime |
| opentelemetry-api | 1.45.1 | Apache-2.0 | runtime |
| psycopg-binary | 3.3.6 | LGPL-3.0-only | runtime |
| Pydantic | 2.14.1 | MIT | runtime |
| pydantic-core | 2.50.1 | MIT | runtime |
| PyYAML | 6.0.3 | MIT | runtime |
| Starlette | 1.9.0 | BSD-3-Clause | runtime |
| typing-extensions | 4.16.0 | PSF-2.0 | runtime |
| typing-inspection | 0.4.4 | MIT | runtime |
| tzdata | 2026.5 | Apache-2.0 | runtime |
| uvloop | 0.23.0 | MIT и Apache-2.0 (двойная) | runtime (только Linux) |
| watchfiles | 1.3.0 | MIT | runtime |
| websockets | 17.3 | BSD-3-Clause | runtime |
| attrs | 26.1.0 | MIT | dev (зависимость jsonschema) |
| jsonschema-specifications | 2025.9.1 | MIT | dev (зависимость jsonschema) |
| referencing | 0.37.0 | MIT | dev (зависимость jsonschema) |
| et-xmlfile | 2.0.0 | MIT | dev (зависимость openpyxl) |
| rpds-py | 2026.9.1 | MIT | dev (зависимость referencing) |
| certifi | 2026.10.19 | MPL-2.0 | dev (зависимость HTTPX) |
| colorama | 0.4.6 | BSD | dev (только Windows) |
| httpcore | 1.0.9 | BSD-3-Clause | dev |
| iniconfig | 2.3.1 | MIT | dev |
| packaging | 26.3 | Apache-2.0 или BSD-2-Clause | dev |
| pluggy | 1.7.0 | MIT | dev |
| Pygments | 2.21.0 | BSD-2-Clause | dev |

Парсеры новостей (`app/parser`) и импорт данных (`app/data_import`) **не добавляют сторонних
зависимостей**: используются только стандартная библиотека Python (`urllib`, `xml.etree`,
`html.parser`, `email.utils`, `concurrent.futures`) и перечисленные выше пакеты. Покрытие
тестов измерялось разово утилитой `coverage` (`uv run --with coverage`), в зависимости проекта
она не входит.

## Пакеты ML-образа (`requirements-ml.txt`, образ `alpha-hack-ml`)

Ставятся поверх зависимостей `uv.lock` командой `uv pip install` в `deploy/Dockerfile.ml`; версии
закреплены. PyTorch берётся в сборке только для CPU (индекс `download.pytorch.org/whl/cpu`).
Лицензии взяты из метаданных пакетов в собранном образе.

| Пакет | Версия | Лицензия | Использование |
| --- | --- | --- | --- |
| PyTorch (CPU) | 2.14.0 | BSD-3-Clause и другие, перечисленные в метаданных (Apache-2.0, MIT, BSL-1.0) | Расчёт эмбеддингов и реранкера |
| Transformers | 5.14.1 | Apache-2.0 | Загрузка и запуск моделей |
| NumPy | 2.4.6 | BSD-3-Clause AND 0BSD AND MIT AND Zlib AND CC0-1.0 | Векторы и косинусная близость |
| safetensors | 0.8.0 | Apache-2.0 | Чтение весов |
| tokenizers | 0.22.2 | Apache-2.0 | Токенизация |
| HTTPX | 0.28.1 | BSD-3-Clause | Запросы к API LLM |
| huggingface_hub | 1.33.0 | Apache-2.0 | Скачивание весов (только сервис `models`) |

## npm-пакеты интерфейса (`frontend/package-lock.json`)

Всего в lock-файле 285 пакетов (MIT, Apache-2.0, ISC, BSD, MPL-2.0, BlueOak-1.0.0, MIT-0, CC0-1.0,
CC-BY-4.0, Python-2.0). В браузерную сборку попадают только пакеты группы `runtime`;
шрифты не поставляются, используется системный стек. Прямые зависимости:

| Пакет | Версия | Лицензия | Группа |
| --- | --- | --- | --- |
| @tanstack/react-query | 5.104.5 | MIT | runtime |
| react | 18.3.1 | MIT | runtime |
| react-dom | 18.3.1 | MIT | runtime |
| react-router-dom | 6.30.6 | MIT | runtime |
| Vite | 8.3.5 | MIT | dev (сборка) |
| @vitejs/plugin-react | 6.1.2 | MIT | dev (сборка) |
| TypeScript | 5.9.3 | Apache-2.0 | dev |
| ESLint, @eslint/js | 9.39.5 | MIT | dev |
| eslint-plugin-react-hooks | 7.1.1 | MIT | dev |
| typescript-eslint | 8.72.0 | MIT | dev |
| Prettier | 3.6.2 | MIT | dev |
| Vitest | 5.0.5 | MIT | dev |
| jsdom | 30.1.3 | MIT | dev |
| @testing-library/react, jest-dom, user-event | 16.3.3, 7.0.1, 14.6.8 | MIT | dev |
| @playwright/test | 1.64.1 | Apache-2.0 | dev (браузерные тесты) |
| ajv, ajv-formats | 8.20.0, 3.0.1 | MIT | dev (проверка схем) |
| @types/node, @types/react, @types/react-dom | 24.19.2, 18.3.31, 18.3.7 | MIT | dev |

## Среда и контейнеры

| Компонент | Версия | Лицензия (по документации проектов, пакетно не проверялась) | Использование |
| --- | --- | --- | --- |
| Python | 3.12.15 | PSF License | Среда выполнения (образ `python:3.12-slim`, Debian) |
| PostgreSQL | 17.11 | PostgreSQL License | База данных (образ `pgvector/pgvector:pg17`, Debian 12) |
| pgvector | 0.8.7 | PostgreSQL License | Расширение включено; колонок с векторами и индексов нет (поиск считается в ML-воркере) |
| uv | 0.9.30 (образ приложения), 0.12.17 (ML-образ), 0.13.4 (на машине разработчика) | MIT или Apache-2.0 | Установка зависимостей по `uv.lock` |
| Node.js / npm | 24.22.1 (образ `node:24.22.1-alpine`) | MIT (Node.js) | Сборка интерфейса |
| nginx | 1.28 (образ `nginx:1.28-alpine`) | BSD-2-Clause | Раздача интерфейса и прокси `/api` |
| Docker Desktop / Docker Compose | 29.7.2 / 5.4.0 | на условиях Docker | Запуск всего стека одной командой |

Образы содержат пакеты Debian и других проектов со своими лицензиями; их полный перечень не
составлялся. Образ приложения собирается из `Dockerfile` без `.env`, тестов и данных
(`.dockerignore`).

## Данные и источники

- **Данные Альфа-Банка** (обезличенные компании, платежи, связи физлиц) предоставлены
  организаторами хакатона. Импортируются очищенные файлы `03_CLEANED_CSV` (85 513 компаний,
  1 380 432 платежа, 12 514 связей); идентификатор `U_428697` с 12 разными организациями и
  153 связанных платежа исключены (карантин). Данные находятся только в локальной базе, в Git не
  входят (`*.csv`, `exports/` в `.gitignore`). Разъяснения организаторов по полям собраны в
  `docs/hackathon-context.md`.
- **Аналитические PDF банка** (9 файлов, сканы без текстового слоя) в приложение не загружаются и
  не обрабатываются; позиции банка приложение не выдаёт. Интерфейс сообщает об отсутствии
  банковского контекста и не подставляет сгенерированных цитат.
- **Вымышленные данные для демонстрации** (`sample_data/`, 12 компаний, 14 платежей, 8 связей)
  созданы генератором `scripts/make_sample_data.py`; настоящих компаний и людей они не описывают.
- **Внешние новости** собирает наш парсер без AI:
  - «Коммерсантъ», RSS раздела «Экономика»: заголовок, краткое описание, дата и ссылка.
  - «Ведомости», RSS `news.xml`: заголовок, дата, ссылка и **текст статьи**, загружаемый со
    страницы по ссылке.
  Права на тексты принадлежат изданиям. В базе и в выгрузках хранятся только для работы над
  хакатоном; публиковать или передавать их третьим лицам нельзя. Правила «Ведомостей» ограничивают
  автоматическое извлечение и воспроизведение текстов; команда приняла решение оставить сбор, см.
  `docs/hackathon-context.md`. Условия «Коммерсанта» (страница «Правовая информация») не изучались.
  Ссылка на первоисточник сохраняется в поле `url` каждой новости.
- **Документы организаторов**: закреплённый документ «Вопросы и ответы с вебинара», инструкция по
  ключам, официальные правила (последние не читались). Они использованы только как требования.

## Модели, сервисы и имитации

- **Эмбеддинги: RoSBERTa** (`ai-forever/ru-en-RoSBERTa`, ревизия
  `89fb1651989adbb1cfcfdedafd7d102951ad0555`, лицензия MIT, около 1,6 ГБ). Запускается локально
  на CPU в контейнере воркера; веса скачивает сервис `models`, контрольная сумма проверяется.
- **Реранкер: Mixedbread `mxbai-rerank-base-v2`** (`mixedbread-ai/mxbai-rerank-base-v2`, лицензия
  Apache-2.0, около 1 ГБ). Запускается локально на CPU. Другие реранкеры (`Qwen3-Reranker`
  0,6B и 4B, `BAAI/bge-reranker-v2-m3`) доступны как явные варианты `ML_RERANKER` для сравнений
  и по умолчанию не скачиваются.
- **Генерация: разрешённые организаторами LLM через их API** (OpenAI-совместимый шлюз,
  `https://api.alfahack-gateway26.ru/v1`, запасной `https://changellenge.up.railway.app/v1`).
  По умолчанию `deepseek/deepseek-v4.1-flash` для выпусков и чата; допустимы только
  `google/gemma-4-26b-a4b-it`, `z-ai/glm-5.3-flash`, `qwen/qwen3.6-35b-a3b`,
  `deepseek/deepseek-v4.1-flash`, `qwen/qwen3-vl-30b-a3b-instruct`, `moonshotai/kimi-k2.6`
  (список проверяется в коде настроек). Модели размещены у организаторов и не входят в
  репозиторий; в запрос уходят тексты новостей и профиль компании из очищенных данных.
  **Ключ API выдан организаторами, в репозитории, образах и браузерном коде его нет**, он читается
  воркерами из `.env`. Время выпуска и стоимость ограничены общим бюджетом ключа.
- **Не используются** OCR, внешние AI-сервисы вне перечисленных, автономные агентные
  платформы, банковские API, платёжные интеграции, регистрация, push-сервисы. Банковские PDF
  не обрабатываются.
- **Имитации:** вход в интерфейс демонстрационный (профили из таблицы `users`, пароль не
  проверяется), заявка менеджеру и рекламные блоки в интерфейсе — макеты, действий они не
  выполняют. Демо-пользователи («Демо-пользователь N») вымышлены и не являются системой
  авторизации. Тестовые данные, адреса `example.test` и тексты в RSS-fixtures
  (`tests/parser/fixtures`) вымышлены: они повторяют структуру источников, но не содержат
  реальных публикаций.
