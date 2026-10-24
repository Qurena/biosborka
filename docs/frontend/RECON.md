# Разведка и план frontend-интеграции

BASE_SHA: `b19a56cb4a8411c4fa263cba34def30471ffa158`, рабочая ветка `dasha`.
Исходные незакоммиченные изменения и SHA-256 защищённых файлов сохранены
в `BASELINE.json`. Ветка не переключается, reset/clean/checkout не используются.

Приоритет: указание пользователя → FRONTEND_PROMPT_REVISED_2026-10-24.md
и ARCHITECTURE_REVIEW_2026-10-24.md → визуальные требования ZIP.
Входные документы и HTML сохранены локально в игнорируемом data/frontend-reference.
Запрет backend из старого ZIP заменён явным поручением серверной интеграции.

Существуют /health, /news, /dev/users; нет frontend, auth, HTTP дайджестов,
хранилища выпусков/чатов или job worker. ML bridge/follow-up и публичные DTO есть.
Node устанавливается отдельно для изолированных сборок. Рабочие процессы,
приватный .env, рабочая БД и текущая миграция не меняются при реализации.

## Выбранная структура

- React 18 + TypeScript strict + Vite, Router 6, TanStack Query, plain CSS.
- Единый DigestApi, отдельные http/mock адаптеры, синтетические UUID-фикстуры.
- Новые /api/v1 роутеры, отдельные настройки и сервисы, httpOnly демосессии.
- Новые модели на существующем Base; следующая миграция 0004 только для них.
- PostgreSQL jobs с lease/fencing, отдельный worker, ML за пределами HTTP.
- Выпуск уникален по компании/московской дате/роли; чат по выпуску/владельцу.
- TTL 72 часа, архив следующего дня read-only, сохранение tombstones при cleanup.
- Реальная реклама отсутствует, importance/lead/tags не выдумываются.

Затрагиваются frontend/, docs/frontend/, новые app/api/digest*.py,
app/services/, app/workers/, app/db/digest_models.py, миграция 0004 и тесты.
Минимальные общие правки: app/main.py (роутер), migrations/env.py (metadata),
app/db/__init__.py (регистрация новых моделей), env/ignore/CI по необходимости.
Защищённые ML, парсер, импорт, старые модели и миграции не переписываются.
Docker расширяется только overlay; существующие сервисы не перенастраиваются.

## Проверки

TestClient и контролируемые ML-функции; отдельные временные схемы
alpha_hack_test для конкурентной постановки/lease/миграций. Ни одной миграции
на alpha_hack, ни одного live LLM-вызова. Frontend typecheck/lint/build,
unit и изолированные Playwright e2e/screenshot по референсу.
