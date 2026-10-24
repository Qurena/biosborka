# Локальный запуск Windows после общего merge

24 октября 2026. Текущая `dasha` обновлена fast-forward до
`b19a56cb4a8411c4fa263cba34def30471ffa158` из `origin/vlad`.
Backend, парсер, импорт, миграция `0003`, Docker и ML теперь уже объединены
в опубликованной ветке. Копировать старый backend поверх неё не требуется.
Локальные изменения ограничены Windows-запуском, dev-зависимостями и документацией.
`app/` и миграции соответствуют опубликованному коммиту.

Прежние незакоммиченные изменения сохранены в Git stash
`dasha local Windows integration before b19a56c` и в
`data/backups/before-merged-stack-*/working-files.zip`.
Там же находятся patch, резервный `pg_dump -Fc` и копия локального `.env`.
Локальные данные, модели и секреты не входят в Git. Stash целиком применять
поверх нового кода не нужно: он содержит прежние копии уже объединённых файлов.

[Новый исходный отчёт](reference/MERGED_STACK_CHECK_2026-10-24.md).
[Фактическая проверка этого компьютера](verification-2026-10-24-merged-local.md).

## API и база

PostgreSQL 17.11 с pgvector 0.8.7: `localhost:5433`.
Рабочая БД — `alpha_hack`, отдельная тестовая — `alpha_hack_test`.
Каталог PostgreSQL — `%LOCALAPPDATA%\alfahackaton\postgresql-17\pgsql`,
данных — `%LOCALAPPDATA%\alfahackaton\pgdata17`.
Действующая миграция — `0003`; новые таблицы и повторный импорт для обновления не нужны.
Пароль приложения берётся из прежнего локального `.env`.

Из PowerShell в корне проекта:

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File scripts/start_windows.ps1
```

Это политика только дочернего процесса. Скрипт запускает подготовленный
PostgreSQL при необходимости, применяет недостающие миграции, запускает
API скрытым процессом и проверяет соединение с БД через `/health`.
API: <http://127.0.0.1:8000/docs>.
Логи: `data/runtime/api.stdout.log`, `data/runtime/api.stderr.log`.

```powershell
curl.exe --noproxy "*" http://127.0.0.1:8000/health
curl.exe --noproxy "*" "http://127.0.0.1:8000/news?limit=2"
curl.exe --noproxy "*" http://127.0.0.1:8000/dev/users
```

Прикладные HTTP-маршруты остаются `/health`, `/news`, `/dev/users`.
HTTP дайджеста/уточнений, очередь, chat ownership, история и TTL ещё не реализованы.
Наличие Python-функций bridge/follow-up не добавляет HTTP-маршруты автоматически.

Для остановки API, запущенного в фоне:

```powershell
$listener = Get-NetTCPConnection -LocalAddress 127.0.0.1 -LocalPort 8000 -State Listen -ErrorAction SilentlyContinue
if ($listener) { Stop-Process -Id $listener.OwningProcess }
```

Для разработки в видимом терминале после остановки фонового API:

```powershell
.\.venv\Scripts\python.exe -m uvicorn app.main:app --reload
```

Остановка в этом терминале — Ctrl+C. Остановка PostgreSQL с сохранением данных:

```powershell
& "$env:LOCALAPPDATA\alfahackaton\postgresql-17\pgsql\bin\pg_ctl.exe" -D "$env:LOCALAPPDATA\alfahackaton\pgdata17" -m fast -w stop
```

## Новые Python-интерфейсы

- `app.ml.bridge.run_for_company` возвращает `PipelineRun`: публичный `response`
  типа `DigestResponse` и приватный `private_snapshot` для серверного хранения.
- `app.ml.followup.answer_followup` отвечает по сохранённому выпуску.
- Публичные схемы: `ml.delivery.v1`, `ml.followup.v1` в `docs/contracts`.
- Явно синтетические примеры для frontend: `docs/examples`.

В работе Даши проверяются возвращаемые значения и контракты. Оценка качества
ML и запуск генеративных моделей в текущую задачу не входят.
Для безопасной локальной проверки подготовлен приватный
`data/deployment/local.env`: та же БД, CPU, `ML_CACHE_ONLY=true`,
`ML_GENERATE=false`, `ML_RERANKER=none`. Ключа LLM в нём нет.

Пример проверки нового CLI из существующего кэша (выбрать новый выходной файл):

```powershell
.\.venv\Scripts\python.exe -m app.ml --env-file data/deployment/local.env --company-id U_8318 --role CFO --output data/merged-stack-verification/new-cfo.json
```

Публичный DTO из полученного приватного snapshot:

```powershell
.\.venv\Scripts\python.exe -m app.ml.delivery_cli --snapshot data/merged-stack-verification/new-cfo.json --output data/merged-stack-verification/new-cfo-public.json
```

Без генерации корректный статус — `retrieval_only`, `analysis=null`;
это не готовая аналитика. Если кэша нет, `INDEX_NOT_READY` требует подготовки
со стороны ML, а не подстановки фиктивного успешного результата.

Основной генеративный путь общего кода — API организаторов через `ALFA_LLM_*`.
Приватный ключ автора и его env не скачиваются вместе с Git. Старый локальный
llama.cpp автора на `127.0.0.1:8081` выключен; общий endpoint ноутбука отсутствует.
В этой проверке внешние API и генерация не использовались.

## Проверки и данные

```powershell
$env:PYTHONUTF8 = '1'
$env:CLEANED_CSV_DIR = "$PWD\data\03_CLEANED_CSV"
$testTemp = Join-Path $env:TEMP ('ah-' + [guid]::NewGuid().ToString('N').Substring(0,8))
& "$env:USERPROFILE\.local\bin\uv.exe" run --no-sync --env-file .env pytest -q -rs -p no:cacheprovider --basetemp "$testTemp"
.\.venv\Scripts\ruff.exe check .
.\.venv\Scripts\ruff.exe format --check .
```

NumPy/jsonschema находятся в locked dev-группе. `uv sync --locked --inexact`
сохраняет дополнительные ML-пакеты. Обычный exact sync может их удалить;
для CLI используется текущая `.venv` либо `uv run --no-sync`.
Короткий временный путь pytest обходит лимит длины путей Windows.

CSV уже импортированы, повторная загрузка при запуске не нужна.
На этом ПК сохранены 174 новости; 279 в отчёте автора — его локальная БД,
она не переносится через Git. Для отдельного обновления новостей:

```powershell
.\.venv\Scripts\python.exe -m app.parser.ingest
```

Парсер/планировщик не запускается API автоматически. Docker на этом ПК
отсутствует; наличие успешного CI у автора не означает локального запуска Docker.
