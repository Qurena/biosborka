# Локальная БД для экспериментов RAG

Windows, Python 3.12. После установки зависимостей:

```powershell
uv sync --locked
uv run python scripts/local_rag_db.py setup
uv run --env-file .env alembic upgrade head
uv run python -m scripts.seed_rag_news
uv run uvicorn app.main:app --host 127.0.0.1 --port 8000
```

`setup` создаёт отдельный переносимый PostgreSQL 17.5 с pgvector 0.8.0,
слушающий только `127.0.0.1:55432`. Служба Windows, автозапуск и глобальный PATH
не меняются. Двоичные файлы взяты из версии 0.2.2 пакета
[@boomship/postgres-vector-embedded](https://github.com/boomship/postgres-vector-embedded/tree/v0.2.2),
SHA-256 архива проверяется перед использованием. Это локальная песочница,
не конфигурация финального развёртывания. Версия 17.5 фиксирована пакетом;
обновление сборки PostgreSQL — отдельная операция.

Создаются две независимые базы:

- `alpha_hack_rag`: корпус для экспериментов.
- `alpha_hack_test`: автоматические интеграционные тесты создают и удаляют
  только свои случайные схемы в этой базе.

Пользователь приложения `vlad_local` не суперпользователь. Случайные пароли
и строки подключения сохраняются в игнорируемых `.env` и
`data/postgres17/credentials.json`. Они не выводятся в консоль и не коммитятся.
Существующий `.env` другого подключения не перезаписывается.

## Данные

Начальная проверенная загрузка: 80 новостей, 78 из экономической/деловой RSS-ленты
«Коммерсанта», 2 из пресс-релизов Банка России. Источники:

- https://www.kommersant.ru/rss/section-economics.xml
- https://www.kommersant.ru/rss/section-business.xml
- https://www.cbr.ru/rss/RssPress

Хранятся реальные `title`, `text`, `source`, `url`, `published_at` и UUID базы.
`text` — RSS-анонс, не полный текст статьи. LLM при сборе не используется.
Тексты не переписываются и отсутствующие сведения не выдумываются.
Тематические RSS-ленты дают начальный набор; полной новостной ленты за 72 часа
они не гарантируют. Новости банка здесь — внешние пресс-релизы ЦБ, они не являются
выданными аналитическими PDF Альфа-Банка.

Скрипт загружает до 80 свежих уникальных публикаций за доступные 72 часа,
требуя минимум 40. HTML/entities очищаются, даты приводятся к UTC,
неполные записи пропускаются. URL уникален: повторный запуск не создаёт дублей.
Дополнительные строки не удаляются. Сбой HTTP/XML не маскируется пустой выборкой.

`scripts/seed_rag_news.py` — загрузчик экспериментального набора, отдельный
от производственного парсера коллеги и его контракта `docs/parser-handoff.md`.

Снимки RSS, `news.jsonl`, исходный манифест и результат последней загрузки
лежат в игнорируемой `data/rag-corpus/`. Повтор без сетевых запросов:

```powershell
uv run python -m scripts.seed_rag_news --input data/rag-corpus/news.jsonl
```

Загрузчик отказывается писать в базу с именем, отличным от `alpha_hack_rag`.
Данные и модели не включаются в Git.

## Повторный запуск и проверка

После перезагрузки ноутбука:

```powershell
uv run python scripts/local_rag_db.py start
uv run uvicorn app.main:app --host 127.0.0.1 --port 8000
```

API: http://127.0.0.1:8000/docs ; данные: http://127.0.0.1:8000/news?limit=100 .
Остановка БД с сохранением данных:

```powershell
uv run python scripts/local_rag_db.py stop
```

Тесты и проверки:

```powershell
uv run --env-file .env pytest
uv run ruff check .
uv run ruff format --check .
```

## Модели и ограничения

[Официальный Q&A, пункты 5–9](https://docs.google.com/document/d/13pvLYHpKfho3xQOWVIbFl9bIkJybSXtQWJ_LN-HyAZI/edit):
embeddings, rerankers и классический ML не ограничены списком генеративных LLM.
Например, можно сравнить `BAAI/bge-m3` и `intfloat/multilingual-e5-small`.
Это кандидаты экспериментов; модель/размерность пока не фиксируются в общей
схеме, vector(N) не добавляется. Генерация должна использовать разрешённые:
Gemma 4 26B A4B, GLM-5.3-Flash, Qwen3.6 35B A3B, DeepSeek-V4.1-Flash,
Qwen3-VL-30B-A3B-Instruct или Kimi-K2.6.

Проверенное железо: Ultra 9 275HX, 24 ядра, RTX 5070 Ti Laptop 12 ГБ VRAM,
около 32 ГБ RAM. При проверке свободно около 14 ГБ RAM.
Для разрешённой Gemma есть [официальная Q4-сборка Google](https://huggingface.co/google/gemma-4-26B-A4B-it-qat-q4_0-gguf),
файл `gemma-4-26B_q4_0-it.gguf` — 14 439 363 584 байта (~13.45 GiB),
revision `d1c082be9cf3c8a514acf63b8761f4b41935842e`.
Одни веса превышают VRAM, поэтому нужен гибридный CPU/GPU offload и запас
для KV-cache, с измерением фактической скорости. Квантизация не означает,
что MoE-модель хранит только активные параметры.

Embeddings E5-small и BGE-M3 уже проверены на GPU; в отдельной схеме `rag_lab`
хранятся 160 векторов. Вход — профиль компании, без вопроса пользователя.
Результаты, ограничения данных и запуск генерации — в [журнале экспериментов](rag-experiments.md).
