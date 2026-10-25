# Запуск новой интеграции

Этот файл — инструкция для следующего согласованного запуска. Во время разработки
рабочие процессы не перезапускались, `docker compose up/down` не выполнялся,
миграция 0004 к рабочей БД не применялась, live LLM не вызывалась.

## 1. Только интерфейс

[frontend/README.md](../../frontend/README.md) содержит команды mock и HTTP.
Mock не требует БД/worker. Четыре синтетических состояния результата, подготовка
и ошибка переключаются в development. Production-панели DTO нет.

## 2. Подготовка реального режима

Уже существующие PostgreSQL 17, данные, демопользователи и ML-модуль используются
повторно. CSV не импортировать. В production-сборке API по-прежнему нет ML-библиотек;
они нужны только процессу worker, для которого есть существующий ML-образ.

1. Остановить прежний API через Ctrl+C в его терминале, когда будет разрешён переход.
2. Сохранить существующий DATABASE_URL. В приватном env добавить необходимые
   настройки из `deploy/digest.env.example`; не перезаписывать текущий `.env`
   целиком шаблоном.
3. Для аналитического worker использовать существующие `ML_*` и `ALFA_LLM_*`
   из `deploy/ml.env.example`: `ML_GENERATE=true`, CPU, `ML_RERANKER=reranker06`,
   доступные локальные веса/кэш и работающий LLM endpoint. При `ML_GENERATE=false`
   штатный pipeline возвращает terminal `retrieval_only`, разбор не готовится.
   Ключи только в серверном приватном env; браузеру они не нужны.
4. Для Vite разрешить ровно используемые Origins, например:
   `DIGEST_ALLOWED_ORIGINS=["http://localhost:5173","http://127.0.0.1:5173"]`.
   Для HTTPS: `DIGEST_COOKIE_SECURE=true` и точный публичный Origin.

Из корня проекта, после разрешённого перехода:

```powershell
uv run --env-file .env alembic upgrade head
uv run --env-file .env uvicorn app.main:app --host 127.0.0.1 --port 8000
```

В отдельном терминале с окружением ML:

```powershell
uv run --env-file .env python -m app.workers.digest
```

`uv run` не устанавливает дополнительные ML-пакеты автоматически: они должны
быть подготовлены по существующей документации ML. Альтернатива — worker-контейнер.
Не требуется второй ML pipeline. Worker использует ровно `run_for_company`
и `answer_followup` с `PipelineSettings()` из серверного окружения.

Теперь запустить frontend в HTTP-режиме и выбрать существующий демопрофиль.
Открытие дайджеста ставит одно задание на компанию/московский день/роль.
Worker выполняет поиск/генерацию, сохраняет выпуск и чат, клиент читает результат.
Если worker не запущен, задание остаётся в очереди; UI не подменяет его примером.

## 3. Docker overlay — подготовлено, локально не исполнялось

Нужны установленный Docker, готовые веса и приватный env для worker.
`POSTGRES_PASSWORD` должен соответствовать существующему тому БД.
`RUNTIME_ENV_FILE` указывает на приватный env с ML-настройками.

Сначала проверить конфигурацию без запуска:

```powershell
docker compose -f docker-compose.yml -f compose.frontend.yaml --profile digest config --quiet
```

Будущий запуск согласованного обновления (изменяет работающий стек):

```powershell
docker compose -f docker-compose.yml -f compose.frontend.yaml --profile digest up -d --build migrate api frontend digest-worker digest-followup-worker
```

Overlay добавляет frontend на http://127.0.0.1:8080 и два процесса одного worker:
`digest-worker --job-kind issue` и `digest-followup-worker --job-kind followup`.
Подготовка поиска не задерживает обработку уточняющих вопросов. Оригинальные
Compose-файлы не редактируются. API получает только дополнительные `DIGEST_*`.
Worker переопределяет ENTRYPOINT на `python -m app.workers.digest`, ждёт миграции,
читает веса `data/models:ro` и использует кэш `data/ml-index`. Его DATABASE_URL
указывает на `postgres:5432`; 5433 — внешний порт хоста.
nginx сохраняет `/api/v1`, раздаёт SPA и не исполняет LLM-запросы.
Не добавлять приватные env в Git или frontend build args.

## 4. Очередь, восстановление и хранение

- Задания хранятся в PostgreSQL. Worker забирает их через SKIP LOCKED,
  продлевает lease heartbeat и проверяет уникальный lease token при публикации.
  Долгих DB-транзакций вокруг ML нет.
- Готовый ответ и terminal статус сохраняются одной транзакцией.
  После перезапуска worker видит queued jobs. Истёкший running job становится
  `WORKER_OUTCOME_UNKNOWN`, без автоматического платного повтора и без кнопки retry.
  Оператор выясняет исход предыдущего вызова; автоматическое exactly-once
  выполнение внешнего провайдера не обещается.
- Ошибку с `retryable=true` повторяют вручную через API. Follow-up использует
  прежний вопрос; issue сохраняет первоначальный cutoff. Одновременно в чате
  разрешён один follow-up.
- Читать и отправлять сообщения можно 72 часа от создания чата, в том числе
  на следующие дни. Владение, роль и TTL проверяются до постановки и перед публикацией.
- Постоянный worker выполняет cleanup между заданиями. Отдельный одноразовый
  запуск очистки: `python -m app.workers.digest --cleanup-only` в серверном env.
  При долгом задании очистка может запоздать до следующего прохода, но доступ
  по TTL уже закрыт сервером. Можно планировать отдельный cleanup-процесс.
- Cleanup удаляет сообщения истёкших чатов и snapshot, когда нет действующих
  зависимых чатов/заданий. Для выпуска без чатов snapshot очищается через 72 часа.
  Метаданные остаются: повторное открытие не обнуляет TTL. Исходные news,
  компании и платежи не удаляются.
- Ежедневного автоматического server trigger нет. Выпуск создаётся по явному
  запросу при открытии дайджеста; исторические выпуски не достраиваются.

## 5. Проверка запросами PowerShell после запуска

```powershell
$base = 'http://127.0.0.1:8000/api/v1'
$headers = @{ Origin = 'http://127.0.0.1:5173' }
$session = New-Object Microsoft.PowerShell.Commands.WebRequestSession
$profiles = Invoke-RestMethod "$base/demo/profiles" -WebSession $session
$profile = $profiles.profiles[0]
$body = @{ user_id = $profile.user_id } | ConvertTo-Json
Invoke-RestMethod "$base/auth/demo" -Method Post -Body $body -ContentType 'application/json' -Headers $headers -WebSession $session
$me = Invoke-RestMethod "$base/me" -WebSession $session
$company = $me.companies[0].company_id
$headers['Idempotency-Key'] = [guid]::NewGuid().ToString()
$issue = Invoke-RestMethod "$base/companies/$company/issues" -Method Post -Body '{}' -ContentType 'application/json' -Headers $headers -WebSession $session
Invoke-RestMethod "$base/issues/$($issue.issue.issue_id)" -WebSession $session
```

Последний GET повторяют до terminal статуса. Запросы к новому API не меняют
формат старых `/health`, `/news`, `/dev/users`. Все новые тела/ответы описаны
в [API_CONTRACT.md](API_CONTRACT.md).
