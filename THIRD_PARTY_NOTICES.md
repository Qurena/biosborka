# Сторонние компоненты и данные

Состояние инфраструктурного этапа на 21 октября 2026 года. Версии Python-
пакетов зафиксированы в `uv.lock`; там же перечислены транзитивные зависимости.
Лицензии ниже взяты из метаданных установленных основных пакетов.

## Основные Python-компоненты

| Компонент | Версия | Лицензия | Использование |
| --- | --- | --- | --- |
| FastAPI | 0.156.8 | MIT | HTTP API |
| Uvicorn | 0.54.0 | BSD-3-Clause | Запуск сервера |
| SQLAlchemy | 2.0.55 | MIT | ORM и SQL |
| psycopg / psycopg-binary | 3.3.6 | LGPL-3.0-only | Подключение к PostgreSQL |
| Alembic | 1.20.0 | MIT | Миграции |
| Pydantic | 2.14.1 | MIT | Проверка данных |
| pydantic-settings | 2.16.1 | MIT | Конфигурация |
| python-dotenv | 1.2.4 | BSD-3-Clause | Локальный `.env` |
| pytest | 9.1.1 | MIT | Тестирование |
| HTTPX | 0.28.1 | BSD-3-Clause | Клиент для тестов |
| Ruff | 0.17.1 | MIT | Проверки и форматирование кода |

Среда: Python 3.12, PostgreSQL 17 и pgvector. При локальной проверке автора
использовались PostgreSQL 17.11 и pgvector 0.8.7. Установка Python и
зависимостей описана для uv; PostgreSQL и pgvector на Mac установлены Homebrew.

## Данные и источники

- Обезличенные компании, платежи и связи физлиц предоставлены в материалах
  Альфа-Хак. Импорт реализован в `app/data_import`; для него
  используется очищенная версия; происхождение и карантин описаны в
  `docs/reference/DATA_CLEANING_REPORT.md`.
- Банковские аналитические PDF предоставлены в том же внешнем пакете.
  Обработчик банковского RAG не реализован; позиции банка в API не выдаются.
- Экспериментальный загрузчик `scripts/seed_rag_news.py` читает экономическую
  и деловую RSS-ленты «Коммерсанта» и пресс-релизы Банка России. Исходные названия,
  RSS-анонсы, даты и ссылки сохраняются в локальную БД без LLM-переписывания.
  Тексты/снимки не распространяются в Git; права остаются у источников.
  URL и границы набора описаны в `docs/rag-sandbox.md`.
- Внешние RSS-кандидаты пользователя: экономическая лента «Коммерсанта» и
  бизнес-лента «Ведомостей». Сетевой сбор реализован в `app/parser`; «Коммерсантъ» отдаёт RSS-описание,
  «Ведомости» — текст доступной статьи. Точные URL сохранены в `docs/next-stage.md`.
- CSV, исходные PDF и архивы с ними не включены в Git. В `docs/reference/`
  сохранены только переданные текстовые описания и статистика.

## Модели, сервисы и имитации

ML-модуль использует локальные embedding/reranker-модели и разрешённый API LLM
организаторов; localhost может быть альтернативным адресом того же клиента.
Банковские API, платёжные интеграции, регистрация и push-сервисы не подключены.
Общая схема API пока без колонок векторов. Локальная схема `rag_lab`
хранит экспериментальные embeddings и выполняет точный cosine поиск.

В быстрых тестах сессия БД заменяется `MagicMock`. В интеграционных тестах
используется настоящий локальный PostgreSQL с синтетическими записями.
Учебные `manual-demo`, `company-001`, отображаемые имена и адреса
`example.test` вымышлены и не являются реальными клиентами или новостями.

Coding assistant применялся для разработки кода и документации. Он не
включён в рабочий пайплайн приложения. При добавлении моделей, datasets,
OCR, frontend или внешних сервисов этот перечень нужно обновить.

## Переносимый локальный PostgreSQL для Windows

Опциональный bootstrap `scripts/local_rag_db.py` загружает фиксированную сборку
[@boomship/postgres-vector-embedded v0.2.2](https://github.com/boomship/postgres-vector-embedded/tree/v0.2.2)
с PostgreSQL 17.5 и pgvector 0.8.0. Обёртка проекта имеет лицензию MIT,
PostgreSQL и pgvector — PostgreSQL License; сопутствующие библиотеки сохраняют
свои лицензии. Двоичные файлы не включаются в репозиторий. SHA-256 архива:
`0c02282569100ba939e66e2fd0dd7904b9ce7c761df4207953dbd99e6cc3f026`.
Это локальная среда экспериментов, а не новая обязательная зависимость backend.

## Локальные эксперименты RAG

Связка `app/ml` использует те же перечисленные ниже RoSBERTa, Qwen Reranker
и разрешённую генеративную модель. Дополнительные зависимости вынесены в
`requirements-ml.txt`; обязательный CUDA wheel в backend не добавлен.
Веса, кэши и исходные данные не распространяются вместе с кодом.

`experiments/` отделён от производственного API. В нём используются PyTorch
2.14.0+cu132 (BSD-3-Clause), Transformers 5.14.1 (Apache-2.0), NumPy 2.4.6
и scikit-learn 1.9.1 (BSD-3-Clause), Hugging Face Hub 1.32.0 и Tokenizers 0.22.2 (Apache-2.0),
Safetensors 0.8.0 (Apache-2.0), SentencePiece 0.2.2 (Apache-2.0).
Точные зависимости — `experiments/requirements.txt`, версии backend не менялись.

- [intfloat/multilingual-e5-small](https://huggingface.co/intfloat/multilingual-e5-small), MIT,
  revision `614241f622f53c4eeff9890bdc4f31cfecc418b3`, 384 измерения. SHA-256 весов:
  `1a55775f53449dac10a2bcbc312469fac40b96d53198c407081a831f81c98477`.
- [BAAI/bge-m3](https://huggingface.co/BAAI/bge-m3), MIT,
  revision `5617a9f61b028005a4858fdac845db406aefb181`, 1024 измерения. SHA-256 весов:
  `b5e0ce3470abf5ef3831aa1bd5553b486803e83251590ab7ff35a117cf6aad38`.
- [ai-forever/ru-en-RoSBERTa](https://huggingface.co/ai-forever/ru-en-RoSBERTa), MIT,
  revision `89fb1651989adbb1cfcfdedafd7d102951ad0555`, 1024 измерения, CLS.
  Проверены `search_query:`/`search_document:` и отдельно `clustering:`.
  SHA-256 `model.safetensors`:
  `afcb28012e36e06c978c3724728dd4b307be21df273eb42453ea69a65d29148e`.
- [Qwen/Qwen3-Embedding-0.6B](https://huggingface.co/Qwen/Qwen3-Embedding-0.6B),
  Apache-2.0, revision `97b0c614be4d77ee51c0cef4e5f07c00f9eb65b3`,
  1024 измерения, last-token pooling, локально BF16. SHA-256 `model.safetensors`:
  `0437e45c94563b09e13cb7a64478fc406947a93cb34a7e05870fc8dcd48e23fd`.
- [Qwen/Qwen3-Embedding-4B](https://huggingface.co/Qwen/Qwen3-Embedding-4B),
  Apache-2.0, revision `5cf2132abc99cad020ac570b19d031efec650f2b`,
  2560 измерений, last-token pooling. SHA-256 двух частей safetensors:
  `e70bfe3c970523fb7ef4eddffed2254ce3f1e7150c3de2af4342de129dd756f8`,
  `ed1b87c8e9eb7e535a1a155e4fd00d9f4dba80e58a6db48a4c9f82cede7079c1`.
- [Qwen/Qwen3-Embedding-8B-GGUF](https://huggingface.co/Qwen/Qwen3-Embedding-8B-GGUF),
  Apache-2.0, revision `69d0e58a13e463cd99a9b83e3f5fee7c10265fab`.
  Официальная Q8_0, 4096 измерений, llama.cpp b11669 Vulkan, last-token pooling.
  SHA-256: `d20ddc71e8a5c4344f2343481e242233a997dc5eaff442427a945836c97b4deb`.
  HF-tokenizer исходной 8B: revision `1d8ad4ca9b3dd8059ad90a75d4983776a23d44af`;
  на контрольных входах проверено совпадение с tokenizer GGUF, включая EOS.
- [intfloat/multilingual-e5-large-instruct](https://huggingface.co/intfloat/multilingual-e5-large-instruct),
  MIT, revision `274baa43b0e13e37fafa6428dbc7938e62e5c439`, 1024 измерения,
  masked mean. SHA-256: `dd6b6e4f52db0a7aff83a13d10e6c5342ef9f6ab799bad3221f4b35ef390fa85`.
- [Qwen/Qwen3-Reranker-0.6B](https://huggingface.co/Qwen/Qwen3-Reranker-0.6B),
  Apache-2.0, revision `e61197ed45024b0ed8a2d74b80b4d909f1255473`, локально BF16.
  SHA-256: `27cd75a405b9c1b46b59abfd88aaa209e6fed2a1972cde9b70e7659537c5e65b`.
- [Qwen/Qwen3-Reranker-4B](https://huggingface.co/Qwen/Qwen3-Reranker-4B),
  Apache-2.0, revision `22e683669bc0f0bd69640a1354a6d0aebcfeede5`, локально BF16.
  SHA-256 двух частей: `cf2e87cbf71fa628961532232e04dd6c19702a0a057f5e2aff95ea1aca4fd488`,
  `78946d22b7f6456ea7a5358dbdf3982de36c5bac1f166a5fd58e18e31db8048a`.
  Реранкеры вычисляют два logits no/yes; свободная генерация текста не используется.
- [Официальная Gemma 4 Q4 Google](https://huggingface.co/google/gemma-4-26B-A4B-it-qat-q4_0-gguf),
  Apache-2.0, revision `d1c082be9cf3c8a514acf63b8761f4b41935842e`. Это квантованная
  разрешённая генеративная модель, не замена другой моделью. Статус запуска — в журнале.
- [llama.cpp b11669](https://github.com/ggml-org/llama.cpp/releases/tag/b11669), MIT,
  Windows Vulkan, commit `620d2225c`. SHA-256 скачанного ZIP:
  `2c07574e7bde71321cb785282b20cc821e951132149eeceeea32ddebdbf0598e`.

- [BAAI/bge-reranker-v2-m3](https://huggingface.co/BAAI/bge-reranker-v2-m3), Apache-2.0,
  revision `953dc6f6f85a1b2dbfca4c34a2796e7dde08d41e`, 567,8M параметров.
  Native XLM-R sequence classifier; sigmoid одного logit, без генерации текста.
- [mixedbread-ai/mxbai-rerank-base-v2](https://huggingface.co/mixedbread-ai/mxbai-rerank-base-v2),
  Apache-2.0, revision `3ea9d4dffa7d12a4f366be8e275c349de9fc9865`, 494M параметров.
  Native chat template для пары query/document, решение по logits токенов 0/1;
  двухлогитная проекция сверяется с полной LM head. Свободная генерация не используется.
  Полные SHA-256 обоих новых весов сохранены в
  `experiments/alternative-reranker-downloads.json`.

Модели, DLL, вектора и исходные RSS не распространяются в Git. Тестовые профили
в `experiments/profile_fixtures.json` искусственные и не подменяют данные кейса.

Qwen Embedding используется через `AutoModel` для скрытых состояний,
без генерации текста. В официальном Q&A соревнования, вопрос 6, embeddings
и rerankers явно освобождены от ограничения списка генеративных LLM.
Сравнение новых моделей — `docs/retriever-model-comparison.md`.
Продолжение с реранкерами, полным контекстом и разбором ответов —
`docs/reranker-research.md`. Разметка v1 составлена coding agent, без независимого
человека-разметчика; её ограничения не скрываются.

SHA-256 загруженных весов Gemma Q4:
`3eca3b8f6d7baf218a7dd6bba5fb59a56ee25fe2d567b6f5f589b4f697eca51d`.
Разрешённая модель реально запускалась локально; результаты приведены в
`docs/rag-experiments.md`. После экспериментов сервер остановлен.
