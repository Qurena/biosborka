# Публикация исправлений docker-unify

Команды выполняет участник команды. Агент commit, push и merge не выполнял.
Перед объединением пройдите сценарий из README с настоящим ключом:
выпуск → разбор → вопрос → ответ → обновление страницы. На текущей машине
400 Python-тестов и 36 frontend-тестов прошли, но ключ пуст и настоящий
LLM-сценарий ещё не проверен. Зелёные тесты его не заменяют.

## 1. Проверить и закоммитить текущие изменения

Команды из корня репозитория, ветка должна быть `docker-unify`:

```bash
git branch --show-current
git status --short
git diff --check
git diff
git add .env.example README.md PROJECT_CONTEXT.md
git add app/ml/errors.py app/ml/bridge.py app/ml/generation.py app/ml/followup.py app/workers/digest.py
git add frontend/src/lib/format.ts frontend/tests/unit/format.test.ts
git add tests/test_llm_configuration.py tests/test_digest_integration.py tests/test_ml_delivery.py
git add docs/jury-guide.md docs/docker-unify-verification-2026-10-25.md docs/publish-to-main.md
git diff --cached --stat
git diff --cached
git commit -m "fix: explain missing LLM credentials and allow digest retry"
```

Файлы `.env`, резервная копия окружения, веса и данные сюда не включены.
Два прежних untracked-документа в `docs/frontend/` оставлены автору и в
этом списке отсутствуют. Если их тоже нужно публиковать, сначала отдельно
просмотрите их. Не заменяйте список на `git add .` без проверки.

## 2. Учесть обновления коллег и отправить ветку

```bash
git fetch origin
git rebase origin/docker-unify
git push -u origin docker-unify
```

При конфликте rebase остановится: разрешите конфликт и выполните
`git add <исправленный-файл>` и `git rebase --continue`; либо отмените
только этот rebase через `git rebase --abort`. Не применяйте force-push.
Если пришли новые изменения кода коллег, повторите соответствующие проверки
перед объединением. Если после fetch push отклонён из-за нового коммита,
повторите fetch/rebase после проверки изменений.

## 3. Создать PR в main и объединить

Через GitHub откройте Pull requests → New pull request:
**base: main**, **compare: docker-unify**. Проверьте diff всего PR и CI.
README теперь описывает запуск и обязательность ключа; банковские PDF
по-прежнему не подключены. После проверки используйте Merge pull request.

Если установлен и авторизован GitHub CLI, команды вместо кнопок:

```bash
gh pr create --base main --head docker-unify --title "Fix digest configuration errors and document jury setup" --body "Adds a recoverable missing-key error, retry regression tests and jury launch instructions. Verified: 400 Python tests, 36 frontend tests, typecheck, lint, build and Docker health. Real LLM/browser end-to-end still requires verification with a local organizer key."
gh pr checks docker-unify
gh pr view docker-unify --web
```

Когда PR проверен и полный пользовательский сценарий пройден:

```bash
gh pr merge docker-unify --merge
git switch main
git pull --ff-only origin main
git rev-parse HEAD
```

Последний полный hash укажите в сдаче. Для приватного репозитория выдайте
доступ жюри `alfa-hack-2026`. Старый тег автоматически на новый коммит
не перемещается; используйте hash фактической сдаваемой версии.
