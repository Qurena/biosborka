# HTTP-контракт frontend-интеграции

Все новые пути начинаются с /api/v1; старые /health, /news, /dev/users не меняются.
Cookie digest_session: httpOnly, SameSite=Lax, Secure через серверную настройку.
Все мутации требуют разрешённый Origin; API не включает CORS для обхода cookie.
Сессия серверная, company/role определяются только из существующего demo User.
Одна компания у профиля. Неизвестная русская роль отклоняется.

| Метод/путь | Ответ |
| --- | --- |
| GET /demo/profiles | {profiles:[{user_id,display_name,company_id,company_label,recipient_role}]} |
| POST /auth/demo {user_id} | 200 {status:"ok"}, cookie |
| POST /auth/logout | 204, отзыв и удаление cookie |
| GET /me | user, today, server_time, companies (одна) |
| POST /companies/{id}/issues {} | 202 IssueResponse для queued/running, 200 terminal |
| GET /companies/{id}/issues?window_hours=72 | {company_id,window_hours,issues} |
| GET /issues/{id} | IssueResponse |
| POST /issues/{id}/retry {} | 202 IssueResponse, только retryable failed |
| GET /chats/{id}/messages | {chat,messages,jobs} |
| POST /chats/{id}/messages {kind:"card",news_id} | 200 {messages,job:null}, без ML |
| POST /chats/{id}/messages {kind:"question",text,news_id,intent} | 202 {messages:[question],job} |
| GET /jobs/{id} | JobRef + messages (результат follow-up) |
| POST /jobs/{id}/retry {} | 202 JobRef; повтор того же вопроса |
| PATCH /companies/{id}/news/{news_id}/state | Частичные pinned/hidden/feedback → полное состояние |
| GET /promos?company_id=&placement=&issue_id= | {placement,items:[]} после проверки доступа |

POST создания/вопроса/retry требует Idempotency-Key (1..128 символов).
Область — user+операция; одинаковый key/body возвращает тот же ресурс,
другое тело с тем же key — 409. Никаких автоматических платных повторов.

IssueResponse = {issue,delivery,news_meta,user_state}.
IssueMeta = {issue_id,company_id,issue_date,recipient_role,job,delivery_status,items_count,chat}.
JobRef = {job_id,status:queued|running|succeeded|failed,error:null|{code,stage,retryable}}.
ChatMeta = {chat_id,created_at,expires_at,can_post}; ChatResponse.chat также issue_id.
`can_post` зависит от `expires_at`: читать и отправлять сообщения можно все 72 часа
с создания чата, независимо от даты выпуска и смены дня. Истёкший чат возвращает 410.
Список выпусков также сохраняет собственный живой чат, если выпуск был создан раньше
обычного 72-часового окна подборки.
ChatMessage = {message_id,role,kind,news_id,intent,text,created_at,followup?}.
NewsUserState = {pinned,hidden,feedback,updated_at}.
feedback = Полезно | Не про мой бизнес | Неточный разбор | Уже знал(а) | null.
news_meta может быть пустым; default importance=null,lead=null,tags=[].

ML JSON хранится без изменений: ml.delivery.v1 / ml.followup.v1. При отсутствии
анализа статус retrieval_only, analysis=null, ai_generated=false; не "готовится".
Приватный snapshot, профиль/платежи, промпты и исключения не выдаются через API.

Ошибки новых маршрутов: {code,message?}. 401 нет сессии; 404 чужой ресурс;
403 запрещённый Origin; 410 CHAT_EXPIRED; 409 конфликт состояния,
идемпотентности или параллельного вопроса; 422 INVALID_INPUT. Старые detail
не меняются. Клиент не смешивает http с mock при ошибках.
503 DATABASE_UNAVAILABLE и 500 INTEGRATION_ERROR также содержат только code,
без SQL, промптов, ключей и traceback. Тело question: text 1..4000 символов,
не только пробелы; news_id и intent (why|todo|source) необязательны.

Порядок: profiles → demo login → me → POST сегодняшний issue → GET issue
до terminal → чат; вопрос → POST → GET job до terminal → GET messages.
Сводка читает только реально сохранённые выпуски. Retry всегда явный.
