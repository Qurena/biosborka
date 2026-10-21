# Сравнение embedding-моделей, 22.10.2026

Продолжение [журнала RAG](rag-experiments.md). Проверяется отбор новостей
из фактического профиля компании без вопроса от получателя.

## Набор и границы оценки

Один неизменный снимок: 80 настоящих RSS-анонсов, шесть компаний из очищенных
CSV: лизинг, оптовая торговля продуктами, компьютерами, химикатами, металлами
и производство тепловой электроэнергии. Те же компании, платежи и связи
физлиц, что в предыдущем эксперименте. Искусственные профили не использовались.
У всех моделей одинаковые тексты новостей: заголовок и сохранённый анонс.

В `experiments/retrieval_judgments.json` зафиксированы 25 положительных пар
«компания — новость»: 2 прямых отраслевых соответствия с оценкой 2,
23 условных с оценкой 1. Остальные пары имеют оценку 0. Условная связь
не становится фактом о компании: например, наличие страны в ФТС не доказывает
маршрут поставки или валюту расчётов. Несколько новостей об одном событии
могут увеличивать recall без увеличения разнообразия дайджеста.

Разметка зафиксирована до результатов RoSBERTa/Qwen; старые результаты
E5/BGE уже были известны. SHA-256 разметки:
`448395f8e11684bd33da85c925673a5afdda33d510578bcc33c335d8eedff3c8`.
Это авторская диагностическая разметка, не независимая экспертная оценка
и не отложенный тест. Сравнение вариантов на этих же шести компаниях
не доказывает качество на новых клиентах. Большинство положительных связей
условные; метрики не являются долей готовых к отправке карточек.

## Кодирование

Каждая модель реально запускалась на RTX 5070 Ti Laptop 12 GB.
Применены способы pooling и префиксы из официальных карточек моделей:

| Модель | Pooling | Профиль / новость | Размерность |
| --- | --- | --- | ---: |
| E5-small | masked mean | `query:` / `passage:` | 384 |
| BGE-M3 | CLS | без префиксов | 1024 |
| ru-en-RoSBERTa search | CLS | `search_query:` / `search_document:` | 1024 |
| ru-en-RoSBERTa topic | CLS | `clustering:` / `clustering:` | 1024 |
| Qwen3-Embedding-0.6B | последний непустой токен | инструкция / без префикса | 1024 |
| Qwen3-Embedding-4B | последний непустой токен | инструкция / без префикса | 2560 |

Инструкция Qwen одинакова для всех профилей и не содержит ответа, должности
или выдуманного запроса: `Given a factual company profile, retrieve business
news relevant to its activity and documented exposures.` Последний токен
выбирается по attention mask, корректно при левом и правом padding.
Все вектора нормированы L2; проверены конечность и единичная норма.
Неиспользуемый pooler RoSBERTa отсутствует в checkpoint: для поиска берётся
скрытое состояние CLS, а не случайно инициализированный pooler_output.

Основное сравнение ограничено 512 токенами у всех моделей. Длиннее лимита
одна новость у E5/BGE/RoSBERTa, две у Qwen из-за различий токенизации.
Ни один профиль не усечён. Дополнительный прогон Qwen 0.6B с лимитом 1024
сохранил лучший отраслевой/core результат; у financial-links nDCG вырос
с 0,361 до 0,385. Он хранится отдельно и не подменяет сравнение при 512.

Семь вариантов входа: отрасль; очищенное от шаблонных слов название отрасли
(`core`); отрасль с регистрацией; с ФТС; с наблюдаемыми платёжными отраслями;
с подтверждёнными банковскими продуктами/ФТС (`facts`); исходная строка JSON
как контроль. Реальные должности в связях физлиц отсутствуют. Роль по-прежнему
задаётся явно для интерпретации дайджеста; из CSV она не угадывается.

## Результаты

| Модель | nDCG@5 при одинаковом входе industry | Лучший вариант из 7 | nDCG@5 лучшего | P@5 лучшего |
| --- | ---: | --- | ---: | ---: |
| e5-small | 0.208 | core | 0.295 | 0.200 |
| bge-m3 | 0.272 | financial-links | 0.331 | 0.167 |
| rosberta-search | 0.392 | industry | 0.392 | 0.267 |
| rosberta-topic | 0.356 | industry | 0.356 | 0.267 |
| qwen3-06b | 0.473 | core | 0.491 | 0.300 |
| qwen3-4b | 0.416 | core | 0.498 | 0.333 |

Сравнение размера: у 4B/core против 0.6B/core выигрыш nDCG всего 0,0074;
P@5 — 10 из 30 против 9 из 30. На оптовике компьютеров 4B/core хуже:
nDCG 0,195 против 0,441. Это не устойчивое превосходство большого размера.
Для быстрых дальнейших экспериментов выбран Qwen 0.6B/core; RoSBERTa search
остаётся отдельным полезным сравнением. Выбор не переносится автоматически
в производственный API.

| Модель | 80 новостей, с | 42 профиля, с | Пик тензоров CUDA, MiB |
| --- | ---: | ---: | ---: |
| e5-small | 0.292 | 0.054 | 299 |
| bge-m3 | 0.295 | 0.161 | 1213 |
| rosberta-search | 0.402 | 0.143 | 902 |
| rosberta-topic | 0.291 | 0.140 | 902 |
| qwen3-06b | 1.034 | 0.373 | 1287 |
| qwen3-4b | 3.061 | 1.516 | 7840 |

Перед замером каждой модели был небольшой прогрев. Это по одному запуску,
а не медианы/p95; частоты GPU, размеры batch (8 против 2 у 4B) и фоновая
загрузка не контролировались. Пик тензоров CUDA не равен всему расходу VRAM.
Qwen работали в BF16: 4B поместилась без квантизации.

P@5 — доля пар с оценкой 1 или 2 среди пяти кандидатов, nDCG@5 учитывает
также порядок и градацию релевантности. Все значения усреднены по шести
компаниям, включая тепловую электростанцию без прямой отраслевой новости.

Фактические примеры: Qwen 0.6B/core ставит отраслевую новость про лизинг
на первое место, RoSBERTa/search/industry — на пятое. У оптовика компьютеров
новая выдача находит сообщение о чипах Samsung/SK Hynix, пропущенное
BGE-M3/industry. Но у всех остаются ошибки: атомная энергетика Китая
не становится персональным операционным событием российской ТЭС.
Близость текстов сама по себе не разрешает отправить такую карточку.
У Qwen 0.6B/core неподтверждённая связь ТЭС с новостью про китайскую атомную
энергетику имеет cosine 0,445, а прямая отраслевая новость про спрос на сталь
для оптовика металлов — 0,369. Один общий порог cosine такую ошибку не исправит:
порог 0,4 пропустил бы первую связь и отсёк вторую.

Три дополнительных фиксированных RRF-объединения (k=60, по 20 кандидатов,
равные веса) не превзошли Qwen 0.6B/core:

| Компоненты | nDCG@5 |
| --- | ---: |
| Qwen 0.6B industry + core | 0,476 |
| Qwen 0.6B industry + RoSBERTa search industry | 0,409 |
| Все три выше | 0,472 |

Эти дополнительные прогоны сделаны после просмотра результатов отдельных
моделей. Разметка, k, глубина и веса не подгонялись. Складывать cosine score
разных моделей напрямую нельзя; RRF использует только позиции в выдаче.

После завершения 4B отдельно проверено RRF двух Qwen/core: nDCG@5 **0,515**,
P@5 0,333, recall@5 0,385. Это лучший диагностический результат данного
эксперимента, но он требует двух наборов embeddings и двух кодировщиков.
Fusion выполнен на сохранённых векторах; время совместного обслуживания
двух моделей не измерялось. Прирост требует проверки на новых компаниях.
Артефакт — `fusion-qwen-sizes.json`, тот же k=60 и depth=20.

## Воспроизведение и артефакты

Ревизии и лицензии — в [THIRD_PARTY_NOTICES](../THIRD_PARTY_NOTICES.md).
Веса проверены SHA-256, в Git не включены. Сначала `hf download` загружает
config/tokenizer и веса в `data/models/`; при зависании больших файлов
`uv run python scripts/download_embedding_weights.py` продолжает загрузку
фиксированных весов через HTTPS Range с проверкой размера и SHA-256.
VPN и системные настройки не меняются. Backend-зависимости не менялись.

```powershell
$mlPython = 'D:\Programming\Python AI ML\.venv\Scripts\python.exe'
$clean = '.local-context/telegram-downloads/full-handoff/03_CLEANED_CSV'
$env:HF_HUB_OFFLINE = '1'
& $mlPython -m experiments.profile_benchmark --companies-csv "$clean/df_Uid_data_hack_clean.csv" --payments-csv "$clean/df_Uid_payment_hack_clean.csv" --persons-csv "$clean/df_Fid_Uid_link_hack_clean.csv" --company-ids U_14366 U_30404 U_185947 U_190452 U_199017 U_182712 --models rosberta-search rosberta-topic --variants industry core facts business countries financial-links all-fields-control --output data/rag-experiments/embedding-models/rosberta
```

Другие прогоны отличаются `--models` и `--output`: `e5-small bge-m3` →
`baseline`; `qwen3-06b` → `qwen06`; `qwen3-4b` → `qwen4b`. Для отдельной
проверки длинного контекста: `qwen3-06b --max-length 1024` → `qwen06-long`.
Код моделей и pooling — `experiments/retrieval.py`.

```powershell
& $mlPython -m experiments.evaluate_retrieval --runs data/rag-experiments/embedding-models/baseline data/rag-experiments/embedding-models/rosberta data/rag-experiments/embedding-models/qwen06 data/rag-experiments/embedding-models/qwen4b
& $mlPython -m experiments.fusion_benchmark --component data/rag-experiments/embedding-models/qwen06 qwen3-06b industry --component data/rag-experiments/embedding-models/rosberta rosberta-search industry --output data/rag-experiments/embedding-models/fusion-qwen-rosberta.json
& $mlPython -m experiments.fusion_benchmark --component data/rag-experiments/embedding-models/qwen06 qwen3-06b core --component data/rag-experiments/embedding-models/qwen4b qwen3-4b core --output data/rag-experiments/embedding-models/fusion-qwen-sizes.json
uv run python -m experiments.vector_store --run data/rag-experiments/embedding-models/qwen06
```

Для генерации дайджеста с выбранным новым baseline используются
`--run data/rag-experiments/embedding-models/qwen06 --retriever qwen3-06b --variant core`.
Разрешённая генеративная модель и явный выбор CEO/CFO остаются прежними.

`evaluate_retrieval` сверяет SHA снимков компаний/новостей и идентичность
входных текстов между моделями. Результаты, полный Top-5, вектора,
токенизация, тайминги и проверки PostgreSQL сохраняются в `data/rag-experiments/`.
Длинный контекст сравнивается отдельно: у него другая конфигурация кодирования.
Его вектора не записываются поверх 512-токенного варианта в `rag_lab`.

Проверены 37 backend-тестов, включая отдельный PostgreSQL; Ruff check/format
и git diff --check. В `rag_lab` сохранены 480 новостных векторов для шести
режимов кодирования. Все 252 dense Top-5 при 512 токенах совпали между
NumPy и PostgreSQL, ошибка cosine <1e-5. Схема новостей и производственные
миграции не менялись. Загрузка весов и все GPU-прогоны завершены; модели
выгружены из GPU после окончания процессов.
