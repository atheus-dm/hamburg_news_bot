import feedparser
import httpx
import re
import logging
from urllib.parse import urlparse, urlunparse
from datetime import datetime, timezone, timedelta
from core.database import is_seen, mark_seen, is_title_seen, is_semantic_recent_duplicate
from collectors.sources_config import RSS_SOURCES, HAMBURG_KEYWORDS, STOP_TITLES

logger = logging.getLogger(__name__)

HEADERS = {
    'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36'
}

# При первом запуске берём только новости не старше 3 часов,
# иначе бот публикует 50-100 накопленных статей сразу.
_first_run = True


def mark_first_run_done():
    global _first_run
    _first_run = False


def _normalize_url_for_hash(url: str) -> str:
    """
    Нормализует URL ТОЛЬКО для целей хеширования/дедупликации.
    Оригинальный URL остаётся нетронутым для отображения в постах.
    """
    url = url.split('#')[0].rstrip('/')
    parsed = urlparse(url)
    # Убираем query string
    clean = urlunparse(parsed._replace(query='', fragment=''))
    # NDR: убираем суффикс ,kurzehh-NNNN перед расширением
    clean = re.sub(r',[\w-]+-\d+(\.\w+)$', r'\1', clean)
    return clean





def _is_stop_title(title: str) -> bool:
    """Проверяет — шаблонная ли это рубрика которая повторяется каждый день."""
    return title.lower().strip() in STOP_TITLES


def _is_junk_url(url: str) -> bool:
    """
    Фильтрует URL которые не являются новостными статьями:
    реклама, еженедельные дайджесты мероприятий, newsletter.
    Вызывается до is_seen — такие URL не тратят вызов LLM.
    """
    junk_patterns = [
        # Реклама и платный контент
        '/anzeige', '/angebotsinformation', '/werbung', '/advertorial',
        '/sponsored', '/promotion', '/partner/', '/anzeigen/',
        'anzeige-', 'werbung-', 'sponsored-',
        '/mopo-marktplatz/', '/marktplatz/',
        # NDR Kurzmeldungen: link и description не соответствуют друг другу
        # (link одной статьи, description другой) — LLM пишет по description
        # но публикует ссылку на совсем другую новость
        ',kurzehh-',
        # Abendblatt: дайджесты мероприятий (LLM галлюцинирует по ним)
        'comedy-kino-kunst', 'erleben-koennen', 'was-sie-diese-woche',
        'tipps-fuer-hamburg', 'hamburg-diese-woche',
        # Zeit Hamburg newsletter (заголовок фиксирован, контент случайный)
        'elbvertiefung-',
        # Abendblatt: аудио-статьи (нет текста, LLM пишет по заголовку)
        '/podcast/', '/audio/', '/hoeren-sie/',
    ]
    url_lower = url.lower()
    return any(p in url_lower for p in junk_patterns)


def _is_hamburg_relevant(title: str, description: str) -> bool:
    text = (title + ' ' + description).lower()
    return any(kw in text for kw in HAMBURG_KEYWORDS)


def _is_recent(entry) -> bool:
    max_age = 3 if _first_run else 24
    pub = entry.get('published_parsed')
    if not pub:
        return not _first_run
    try:
        published = datetime(*pub[:6], tzinfo=timezone.utc)
        return datetime.now(timezone.utc) - published < timedelta(hours=max_age)
    except Exception:
        return True


def fetch_source(source: dict) -> list[dict]:
    try:
        r = httpx.get(source['url'], timeout=12, follow_redirects=True, headers=HEADERS)
        if r.status_code == 404:
            logger.warning(f"[RSS] {source['name']}: 404 — пропускаю")
            return []
        feed = feedparser.parse(r.text)
    except Exception as e:
        logger.error(f"[RSS] {source['name']} — ошибка: {e}")
        return []

    items = []
    for entry in feed.entries:
        raw_url = entry.get('link', '').strip()
        if not raw_url:
            continue

        # Нормализуем URL перед проверкой — ловит обновлённые статьи с новым URL
        display_url = raw_url
        dedup_url = _normalize_url_for_hash(raw_url)

        # Фильтр рекламных и служебных URL — не новостной контент
        if _is_junk_url(display_url):
            logger.debug(f"[RSS] нередакционный URL пропущен: {display_url[:80]}")
            continue

        if is_seen(dedup_url):
            continue
        if not _is_recent(entry):
            continue

        title = entry.get('title', '').strip()
        description = (
            entry.get('summary', '') or entry.get('description', '')
        ).strip()

        # Шаблонные ежедневные рубрики — не публикуем
        if _is_stop_title(title):
            mark_seen(dedup_url, title)
            logger.debug(f"[RSS] стоп-рубрика пропущена: «{title[:60]}»")
            continue

        # Фильтр слишком короткого описания — ИИ "додумывает" факты
        # (newsletter, анонсы без содержания, служебные записи)
        if len(description) < 80:
            mark_seen(dedup_url, title)
            logger.debug(f"[RSS] описание слишком короткое ({len(description)} симв.), пропускаю: «{title[:60]}»")
            continue

        # Дедупликация по заголовку между источниками и между циклами
        if is_title_seen(title):
            mark_seen(dedup_url, title)
            logger.info(f"[RSS] дубль по заголовку пропущен: «{title[:60]}»")
            continue

        # Лёгкая семантическая дедупликация в окне 4 часа:
        # если >=2 ключевых слова уже встречались недавно — пропускаем
        if is_semantic_recent_duplicate(
            title=title,
            description=description,
            hours=4,
            min_overlap=2,
        ):
            mark_seen(dedup_url, title)
            logger.info(f"[RSS] семантический дубль пропущен: «{title[:60]}»")
            continue

        if not source.get('hamburg_only', True):
            if not _is_hamburg_relevant(title, description):
                mark_seen(dedup_url, title)
                continue

        items.append({
            'type': 'news',
            'source': source['name'],
            'url': display_url,       # оригинальный URL для поста
            'dedup_url': dedup_url,   # нормализованный для БД
            'title': title,
            'description': description,
        })
        mark_seen(dedup_url, title)

    if items:
        logger.info(f"[RSS] {source['name']}: {len(items)} новых")
    return items


def _title_key(title: str) -> str:
    """Нормализует заголовок для внутрицикловой дедупликации."""
    return re.sub(r'[^\w]', '', title.lower())


def collect_all_news() -> list[dict]:
    all_items = []
    seen_titles: set[str] = set()
    for source in RSS_SOURCES:
        for item in fetch_source(source):
            key = _title_key(item['title'])
            if key and key in seen_titles:
                logger.info(f"[RSS] дубль в цикле пропущен: «{item['title'][:60]}»")
                continue
            seen_titles.add(key)
            all_items.append(item)
    return all_items
