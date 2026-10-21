# Парсеры источников новостей: что сделано и как добавить новый

Статус на 21 октября 2026 года, ветка `misha` (от `feature/task-1`, коммит `ce21c9d`).
Контракт данных — [parser-handoff.md](parser-handoff.md). Парсер работает без AI,
не подключается к PostgreSQL и ничего не пишет в БД.

## Что реализовано

| Источник | Функция | Модуль | Статус |
| --- | --- | --- | --- |
| Коммерсантъ, RSS «Экономика» | `parse_kommersant_news` | `app/parser/kommersant.py` | готово, проверено на живой ленте |
| Ведомости, RSS | — | — | **не реализовано** (лента из [next-stage.md](next-stage.md) не проверялась) |

Общая логика лежит в `app/parser/common.py`, реестр функций — в `app/parser/__init__.py`
(`SOURCES`). Помимо `parse_kommersant_news` есть `parse_all(since=...)`: вызывает все
зарегистрированные источники, сбой одного не останавливает остальные (его результат — `[]`,
ошибка пишется в лог).

## Столбцы `news` и что заполняет парсер

| Столбец | Тип | Заполняет |
| --- | --- | --- |
| `id` | UUID, PK | backend (SQLAlchemy), парсер не передаёт |
| `title` | TEXT NOT NULL | парсер: `item/title`, очищенный |
| `text` | TEXT NOT NULL | парсер: `item/description`, очищенный (описание RSS, не полный текст) |
| `source` | VARCHAR(255) NOT NULL | парсер: константа источника («Коммерсантъ») |
| `url` | TEXT UNIQUE NOT NULL | парсер: `item/link` без `utm_*` и fragment |
| `published_at` | TIMESTAMPTZ NOT NULL | парсер: `item/pubDate`, приведённая к UTC |

Функция возвращает `list[ParsedNews]` — обычные словари ровно с пятью ключами
`title, text, source, url, published_at`; их можно передать в `News(**item)`.

## Как работает `parse_kommersant_news(*, since=None)`

1. `since=None` → последние 72 часа; naive `since` → `ValueError`.
2. Загрузка `https://www.kommersant.ru/rss/section-economics.xml` (без `utm_source`):
   `urllib`, timeout 15 с, 3 попытки с паузой, ответ не больше 5 МБ.
3. Разбор XML стандартным `xml.etree`; DOCTYPE/ENTITY отклоняются.
4. По каждому `item`: очистка HTML и entities, нормализация URL и даты, затем
   фильтры в порядке: пустые поля → плохой URL → плохая/отсутствующая дата →
   дата из будущего → старше `since` → тематика → дубль URL.
5. Результат отсортирован от новых к старым; в лог пишется одна строка со счётчиками
   (`прочитано`, `возвращено`, пропуски по каждой причине).

Ошибки: недоступность, HTTP-ошибка, битый XML — `ParserError` (наследник `RuntimeError`);
корректная, но пустая или полностью отфильтрованная лента — `[]`.

## Как добавить новый источник (например, Ведомости)

Принцип: **одна функция на источник**, общий код не копируется.

1. Создать `app/parser/<источник>.py` с константами `SOURCE_NAME` и `FEED_URL`, при
   необходимости функцией `is_relevant(raw: RawItem) -> bool` (правило тематики
   именно этого источника) и функцией с тем же контрактом:

   ```python
   def parse_vedomosti_news(*, since: datetime | None = None) -> list[ParsedNews]:
       since = resolve_since(since)
       raw_items = parse_rss_items(fetch_feed(FEED_URL))
       return collect_news(raw_items, source=SOURCE_NAME, since=since,
                           base_url=FEED_URL, is_relevant=is_relevant, log_name="vedomosti")
   ```

2. Зарегистрировать её в `SOURCES` в `app/parser/__init__.py`.
3. Сначала проверить живую ленту (`curl`): доступность, наличие `title/link/pubDate/description`,
   формат даты, какие `category` встречаются, нужны ли особые заголовки.
4. Сохранить маленький fixture в `tests/parser/fixtures/` и написать тесты по образцу
   `tests/parser/test_kommersant.py` (общие функции уже покрыты, тестируется
   только специфика источника).

Если источнику нужен не RSS (HTML-страницы, JSON API), модуль пишет собственный сбор
`list[RawItem]` и передаёт его в тот же `collect_news` — очистка, фильтры и дедупликация
останутся общими.

## Проверено

- `uv run pytest -m 'not integration'` — 54 passed (21 тест каркаса + 33 теста парсера).
- `uv run ruff check .` и `uv run ruff format --check .` — без замечаний.
- Живой запуск 21.10.2026: лента вернула 24 записи, все 24 прошли фильтры.
- Тесты парсера не обращаются к сети (подмена загрузки и `urlopen`). Тесты с PostgreSQL
  (`-m integration`) не запускались: локальная БД не поднималась.

## Известные ограничения

- RSS не гарантирует полное покрытие 72 часов: возвращается то, что есть в ленте.
- `text` — только описание RSS; полный текст статей не загружается.
- Фильтр тематики у «Коммерсанта» опирается на `<category>` («Экономика») и на то, что
  сама лента раздела деловая; отдельного словаря ключевых слов нет.
- Защита сайта отвечает 406 на `Accept: application/rss+xml`, поэтому отправляется
  `Accept: */*` и честный `User-Agent` парсера. Если политика сайта изменится, загрузка
  вернёт `ParserError`, а не пустой список.
- Запись в БД (`INSERT ... ON CONFLICT (url) DO NOTHING`), расписание запуска и
  политика хранения новостей в этот модуль не входят.
- Ведомости не реализованы.
