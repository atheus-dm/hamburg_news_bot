# Hamburg News Bot

Automatischer Bot, der Nachrichten und Veranstaltungen aus Hamburg sammelt, über LLM zweisprachige Beiträge (RU + DE) generiert und diese in Telegram und Facebook veröffentlicht.

## Was das Projekt macht

- Sammelt Nachrichten aus RSS-Quellen und Veranstaltungen aus RSS + HTML-Seiten.
- Filtert irrelevanten/Rauschen-Inhalt und Duplikate.
- Generiert Beitragstexte über ein Kaskaden-LLM-Modell.
- Formatiert Inhalte separat für Telegram und Facebook.
- Veröffentlicht in sozialen Netzwerken und führt Buch über veröffentlichte sowie bereits gesehene Inhalte.

## Architektur und Datenfluss

Nachfolgend der grundlegende Datenfluss von der Quelle bis zu den sozialen Netzwerken.

1. **Anwendungsstart**
   - Einstiegspunkt: `main.py`.
   - Logging wird initialisiert (Log-Rotation in `data/`).
   - SQLite-Datenbank wird über `core/database.py:init_db()` initialisiert.
   - Der Scheduler `core/scheduler.py:run()` wird gestartet.

2. **Scheduler-Zyklen**
   - Datei: `core/scheduler.py`.
   - Nachrichten werden alle `POLL_INTERVAL_NEWS` abgerufen.
   - Veranstaltungen werden alle `POLL_INTERVAL_EVENTS` abgerufen.
   - Es gibt ein Limit für Nachrichtenveröffentlichungen pro Zyklus: `MAX_POSTS_PER_CYCLE`.
   - Es gibt eine Pause zwischen Veröffentlichungen: `PAUSE_BETWEEN_POSTS`.
   - Einmal täglich werden alte Einträge in der Datenbank bereinigt.

3. **Datensammlung (Ingestion)**
   - **Nachrichten (RSS):** `collectors/rss_collector.py`
     - Verwendet die Quellenliste aus `collectors/sources_config.py:RSS_SOURCES`.
     - Lädt Feeds, parst sie, filtert Junk-URLs/Stopp-Rubriken/ältere Einträge.
   - **Veranstaltungen (RSS + HTML):** `collectors/events_collector.py`
     - RSS-Quellen für Veranstaltungen aus `collectors/sources_config.py:EVENT_RSS_SOURCES`.
     - Zusätzlich HTML-Parsing von: `https://www.hamburg.de/kultur/veranstaltungen`.
     - Filtert vergangene Veranstaltungen und Duplikate heraus.

4. **Deduplizierung und Speicherung**
   - Datei: `core/database.py` (SQLite, Datenbank `data/seen.db`).
   - Tabellen:
     - `seen_items` — was bereits verarbeitet wurde (Hash URL + Hash Titel + Zeitstempel).
     - `published_posts` — Veröffentlichungsstatus pro Plattform.
   - Wichtiger Hinweis: `mark_seen(...)` wird bereits im Collector aufgerufen, daher gilt ein Element bereits als "gesehen", bevor es zur Veröffentlichung kommt.

5. **Beitragsgenerierung durch KI (LLM)**
   - Datei: `core/llm_client.py`.
   - Öffentliche Funktionen:
     - `generate_news_post(...)`
     - `generate_event_post(...)`
   - Kaskade mit Fallback-Modellen:
     1. Gemini
     2. Mistral Small
     3. Mistral Large
     4. Groq (Llama)
   - Nach der Generierung wird eine Nachbearbeitung durchgeführt:
     - Bereinigung von Artefakten,
     - Filterung verbotener Hashtags,
     - Validierung auf Vorhandensein von RU/DE-Blöcken.

6. **Plattformspezifische Formatierung**
   - Datei: `publishers/formatter.py`.
   - `for_telegram(...)`:
     - konvertiert/normalisiert Links, bereitet HTML-Text auf, bereinigt die Struktur.
   - `for_facebook(...)`:
     - bereitet Klartext und einen separaten `link` für die Facebook-Karte vor.

7. **Veröffentlichung in sozialen Netzwerken**
   - Telegram: `publishers/telegram_publisher.py` (`send(...)`).
   - Facebook: `publishers/facebook_publisher.py` (`post(...)`).
   - Beide Publisher werden von `core/scheduler.py:_publish(...)` aufgerufen.
   - Bei Erfolg wird die Veröffentlichung in `published_posts` festgehalten.

## Projektstruktur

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

## Verwendete Bibliotheken

Die Abhängigkeiten sind in `requirements.txt` festgehalten:

- `feedparser` — Parsing von RSS-Feeds.
- `httpx` — HTTP-Client für Quellen, LLM-API und soziale Netzwerke.
- `python-dotenv` — Laden von Umgebungsvariablen aus `.env`.
- `google-generativeai` — Zugriff auf Gemini-Modelle.
- `groq` — Zugriff auf Groq-API.
- `beautifulsoup4` + `lxml` — HTML-Parsing für Veranstaltungen.
- `huggingface-hub` — in den Abhängigkeiten vorhanden, wird aber im aktuellen Code nicht direkt verwendet.

## Wo die API-Einstellungen und KI-Prompts liegen

### 1) Umgebungsvariablen (API-Schlüssel und Tokens)

- Datei: `.env`.
- Werden im Code über `load_dotenv()` verwendet:
  - `core/llm_client.py`
  - `publishers/telegram_publisher.py`
  - `publishers/facebook_publisher.py`

Wichtige Variablen:

- LLM-API:
  - `GEMINI_API_KEY`
  - `MISTRAL_API_KEY`
  - `GROQ_API_KEY`
- Telegram:
  - `TELEGRAM_BOT_TOKEN`
  - `TELEGRAM_CHANNEL_ID`
- Facebook:
  - `FACEBOOK_PAGE_ID`
  - `FACEBOOK_PAGE_TOKEN`

Im `.env` können zusätzliche/reserve Schlüssel vorhanden sein, die aber nicht zwingend vom aktuellen Code genutzt werden.

### 2) Modellkonfiguration (welches KI-Modell und in welcher Reihenfolge)

- Datei: `core/llm_client.py`.
- Die Konstante `MODELS` definiert:
  - die Fallback-Reihenfolge,
  - `provider`,
  - `id` des Modells,
  - Limits und Pausen.

### 3) Prompts für die KI/LLM

- Datei: `core/llm_client.py`.
- Konstanten:
  - `NEWS_PROMPT` — Vorlage für die Generierung von Nachrichtenbeiträgen.
  - `EVENT_PROMPT` — Vorlage für die Generierung von Veranstaltungsbeiträgen.

Die Prompts sind derzeit direkt im Code hinterlegt und nicht in externen Dateien.

### 4) Konfiguration der Datenquellen

- Datei: `collectors/sources_config.py`.
- Hier werden definiert:
  - `RSS_SOURCES`,
  - `EVENT_RSS_SOURCES`,
  - Filterregeln (`STOP_TITLES`, Schlüsselwörter, verbotene Hashtags),
  - Intervalle/Limits (`POLL_INTERVAL_NEWS`, `POLL_INTERVAL_EVENTS` usw.).

## Schnellstart

1. Python 3.11+ installieren (empfohlen).
2. Virtuelle Umgebung erstellen und aktivieren.
3. Abhängigkeiten installieren:

```bash
pip install -r requirements.txt
```

4. `.env` mit den erforderlichen Schlüsseln erstellen/befüllen.
5. Bot starten:

```bash
python main.py
```

## Logs und Daten

- Logs: `data/bot.log`, `data/bot_errors.log`.
- Deduplizierungsdatenbank: `data/seen.db` (wird automatisch erstellt).
- Logs werden automatisch über `RotatingFileHandler` rotiert.

## Wichtige Sicherheitshinweise

- `.env` enthält sensible Daten (API-Schlüssel/Tokens) und darf nicht in öffentliche Repositories committet werden.
- Logs können diagnostische Informationen zu API-Anfragen enthalten; auch diese sollten besser aus der Versionskontrolle ausgeschlossen werden.
- Falls Schlüssel bereits in den Verlauf oder externe Kanäle gelangt sind, müssen sie umgehend bei den Anbietern rotiert werden.

## Grundlegender Kontext für die Weiterentwicklung

Dies ist die aktuelle funktionierende Architektur, von der aus man gut weiterarbeiten kann:

- `collectors` sind verantwortlich für die Qualität der eingehenden Daten.
- `core` ist verantwortlich für Deduplizierung, Planung und Generierung über LLM.
- `publishers` sind verantwortlich für plattformspezifische Formatierung und Zustellung in die Kanäle.

Diese drei Schichten bestimmen, wo Änderungen bei neuen Anforderungen vorgenommen werden:

- neue Quellen -> `collectors/sources_config.py` + Collector-Klassen,
- Änderung von Stil/Textqualität -> `core/llm_client.py` (Prompts, Kaskade),
- Änderung von Format/Verhalten der Veröffentlichung -> `publishers/formatter.py` und Publisher-Klassen.
