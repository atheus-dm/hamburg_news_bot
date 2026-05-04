# Hamburg News Bot

Автоматический бот, который собирает новости и события по Гамбургу, генерирует двуязычные посты (RU + DE) через LLM и публикует их в Telegram и Facebook.

## Что делает проект

- Собирает новости из RSS-источников и события из RSS + HTML-страниц.
- Фильтрует нерелевантный/шумовой контент и дубликаты.
- Генерирует текст постов через каскад LLM-моделей.
- Форматирует контент отдельно под Telegram и Facebook.
- Публикует в соцсети и ведет учет опубликованного и уже просмотренного контента.

## Архитектура и поток данных

Ниже базовый поток данных от первоисточника до соцсетей.

1. **Запуск приложения**
   - Точка входа: `main.py`.
   - Инициализируется логирование (ротация логов в `data/`).
   - Инициализируется SQLite-база через `core/database.py:init_db()`.
   - Запускается планировщик `core/scheduler.py:run()`.

2. **Планировщик циклов**
   - Файл: `core/scheduler.py`.
   - Новости проверяются каждые `POLL_INTERVAL_NEWS`.
   - События проверяются каждые `POLL_INTERVAL_EVENTS`.
   - Есть лимит публикаций новостей за цикл: `MAX_POSTS_PER_CYCLE`.
   - Есть пауза между публикациями: `PAUSE_BETWEEN_POSTS`.
   - Раз в сутки выполняется очистка старых записей в БД.

3. **Сбор данных (ingestion)**
   - **Новости (RSS):** `collectors/rss_collector.py`
     - Использует список источников из `collectors/sources_config.py:RSS_SOURCES`.
     - Загружает ленты, парсит, фильтрует junk URL/стоп-рубрики/старые записи.
   - **События (RSS + HTML):** `collectors/events_collector.py`
     - RSS-источники событий из `collectors/sources_config.py:EVENT_RSS_SOURCES`.
     - Дополнительно парсит HTML: `https://www.hamburg.de/kultur/veranstaltungen`.
     - Отсекает прошедшие события и дубликаты.

4. **Дедупликация и хранение**
   - Файл: `core/database.py` (SQLite, база `data/seen.db`).
   - Таблицы:
     - `seen_items` — что уже обработано (hash URL + hash title + timestamp).
     - `published_posts` — факт публикации по платформам.
   - Важный нюанс: `mark_seen(...)` вызывается на этапе коллектора, поэтому элемент считается "виденным" до этапа публикации.

5. **Генерация поста нейросетью (LLM)**
   - Файл: `core/llm_client.py`.
   - Публичные функции:
     - `generate_news_post(...)`
     - `generate_event_post(...)`
   - Каскад fallback-моделей:
     1. Gemini
     2. Mistral Small
     3. Mistral Large
     4. Groq (Llama)
   - После генерации выполняется постобработка:
     - чистка артефактов,
     - фильтрация запрещенных хэштегов,
     - валидация наличия RU/DE блоков.

6. **Форматирование под платформу**
   - Файл: `publishers/formatter.py`.
   - `for_telegram(...)`:
     - конвертирует/нормализует ссылки, готовит HTML-текст, подчищает структуру.
   - `for_facebook(...)`:
     - подготавливает plain text и отдельный `link` для карточки Facebook.

7. **Публикация в соцсети**
   - Telegram: `publishers/telegram_publisher.py` (`send(...)`).
   - Facebook: `publishers/facebook_publisher.py` (`post(...)`).
   - Оба publisher вызываются из `core/scheduler.py:_publish(...)`.
   - При успехе фиксируется публикация в `published_posts`.

## Структура проекта

```text
hamburg-bot-final/
├─ main.py
├─ requirements.txt
├─ .env
├─ collectors/
│  ├─ sources_config.py
│  ├─ rss_collector.py
│  └─ events_collector.py
├─ core/
│  ├─ database.py
│  ├─ llm_client.py
│  └─ scheduler.py
├─ publishers/
│  ├─ formatter.py
│  ├─ telegram_publisher.py
│  └─ facebook_publisher.py
└─ data/
   ├─ bot.log
   ├─ bot.log.1
   └─ bot_errors.log
```

## Используемые библиотеки

Зависимости зафиксированы в `requirements.txt`:

- `feedparser` — парсинг RSS-лент.
- `httpx` — HTTP-клиент для источников, LLM API и соцсетей.
- `python-dotenv` — загрузка переменных окружения из `.env`.
- `google-generativeai` — доступ к моделям Gemini.
- `groq` — доступ к Groq API.
- `beautifulsoup4` + `lxml` — HTML-парсинг событий.
- `huggingface-hub` — присутствует в зависимостях, но в текущем коде напрямую не используется.

## Где лежат настройки API и промпты KI

### 1) Переменные окружения (API ключи и токены)

- Файл: `.env`.
- Используются в коде через `load_dotenv()`:
  - `core/llm_client.py`
  - `publishers/telegram_publisher.py`
  - `publishers/facebook_publisher.py`

Ключевые переменные:

- LLM API:
  - `GEMINI_API_KEY`
  - `MISTRAL_API_KEY`
  - `GROQ_API_KEY`
- Telegram:
  - `TELEGRAM_BOT_TOKEN`
  - `TELEGRAM_CHANNEL_ID`
- Facebook:
  - `FACEBOOK_PAGE_ID`
  - `FACEBOOK_PAGE_TOKEN`

Также в `.env` могут быть дополнительные/резервные ключи (например для других провайдеров), но они не обязательно используются текущим кодом.

### 2) Конфигурация моделей (какая нейросеть и в каком порядке)

- Файл: `core/llm_client.py`.
- Константа `MODELS` определяет:
  - порядок fallback,
  - `provider`,
  - `id` модели,
  - лимиты и паузы.

### 3) Промпты для KI/LLM

- Файл: `core/llm_client.py`.
- Константы:
  - `NEWS_PROMPT` — шаблон генерации новостного поста.
  - `EVENT_PROMPT` — шаблон генерации поста события/курса.

Сейчас промпты хранятся прямо в коде, а не во внешних файлах.

### 4) Конфиг источников данных

- Файл: `collectors/sources_config.py`.
- Здесь задаются:
  - `RSS_SOURCES`,
  - `EVENT_RSS_SOURCES`,
  - правила фильтрации (`STOP_TITLES`, ключевые слова, banned hashtags),
  - интервалы/лимиты (`POLL_INTERVAL_NEWS`, `POLL_INTERVAL_EVENTS`, и т.д.).

## Быстрый запуск

1. Установить Python 3.11+ (рекомендуется).
2. Создать и активировать виртуальное окружение.
3. Установить зависимости:

```bash
pip install -r requirements.txt
```

4. Создать/заполнить `.env` необходимыми ключами.
5. Запустить бота:

```bash
python main.py
```

## Логи и данные

- Логи: `data/bot.log`, `data/bot_errors.log`.
- База дедупликации: `data/seen.db` (создается автоматически).
- Логи ротируются автоматически через `RotatingFileHandler`.

## Важно по безопасности

- `.env` содержит чувствительные данные (API-ключи/токены), его нельзя коммитить в публичный репозиторий.
- Логи могут содержать диагностическую информацию по API-запросам, их тоже лучше исключить из VCS.
- Если ключи уже попадали в историю или внешние каналы, их нужно немедленно ротировать у провайдеров.

## Базовый контекст для дальнейшей разработки

Это текущая рабочая архитектура, от которой удобно отталкиваться:

- `collectors` отвечают за качество входящих данных.
- `core` отвечает за дедупликацию, планирование и генерацию через LLM.
- `publishers` отвечают за платформенный формат и доставку в каналы.

Именно эти три слоя определяют, где вносить изменения при новых требованиях:

- новые источники -> `collectors/sources_config.py` + коллекторы,
- изменение стиля/качества текста -> `core/llm_client.py` (промпты, каскад),
- изменение вида/поведения публикации -> `publishers/formatter.py` и publishers.
