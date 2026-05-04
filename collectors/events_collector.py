import feedparser
import httpx
import re
import logging
from datetime import datetime, timezone
from bs4 import BeautifulSoup
from core.database import is_seen, mark_seen, is_title_seen
from collectors.sources_config import EVENT_RSS_SOURCES, LARGE_EVENT_KEYWORDS

logger = logging.getLogger(__name__)

HEADERS = {'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36'}

# Формат заголовков kultur-hamburg.de:
# "Mo. 20.04. · 11:00 Uhr: Kategorie: Название события"
KULTUR_HH_TITLE_RE = re.compile(
    r'^(?P<weekday>\w+\.?\s+)?'
    r'(?P<date>\d{2}\.\d{2}\.(?:\d{4})?)?'
    r'\s*[·•]?\s*'
    r'(?P<time>\d{1,2}:\d{2}\s*Uhr)?'
    r'[:\s]*'
    r'(?P<category>[^:]+):'
    r'\s*(?P<title>.+)$'
)


def _parse_kultur_title(raw_title: str) -> tuple[str, str, str]:
    """
    Парсит сырой заголовок kultur-hamburg.de.
    Возвращает: (чистое_название, дата_строка, категория)
    """
    raw_title = raw_title.strip()
    m = KULTUR_HH_TITLE_RE.match(raw_title)
    if m:
        title = m.group('title').strip()
        date_part = m.group('date') or ''
        time_part = m.group('time') or ''
        category = m.group('category').strip() if m.group('category') else ''

        # Чистим дату
        date_str = date_part.strip()
        if time_part:
            date_str = f"{date_str} {time_part}".strip() if date_str else time_part

        # Убираем мусорные категории из названия
        if category.lower() in ('sonstiges kultur', 'ausstellung', 'konzert',
                                 'theater', 'tanz', 'lesung', 'workshop', 'kurs',
                                 'vortrag', 'film', 'führung', 'mitmach'):
            category = category.title()

        return title, date_str, category
    # Не распарсилось — возвращаем как есть
    return raw_title, '', ''


def _is_past_event(date_str: str) -> bool:
    if not date_str:
        return False
    now = datetime.now()
    for fmt in ('%d.%m.%Y', '%d.%m.', '%Y-%m-%d', '%d.%m.%Y %H:%M Uhr', '%d.%m. %H:%M Uhr'):
        try:
            d = datetime.strptime(date_str.strip()[:len(fmt)+2], fmt)
            # Для форматов без года берём текущий
            if d.year == 1900:
                d = d.replace(year=now.year)
            return d < now
        except ValueError:
            continue
    return False


def _is_large(title: str, description: str) -> bool:
    text = (title + ' ' + description).lower()
    return any(kw in text for kw in LARGE_EVENT_KEYWORDS)


def _make_item(url, title, description, date, location, source, large, item_type='event') -> dict:
    return {
        'type': item_type,
        'source': source,
        'url': url,
        'title': title,
        'description': description,
        'date': date,
        'location': location,
        'is_large': large,
    }


# -------------------------------------------------------
# kultur-hamburg.de RSS
# -------------------------------------------------------
def fetch_kultur_hamburg(source: dict) -> list[dict]:
    try:
        r = httpx.get(source['url'], timeout=15, follow_redirects=True, headers=HEADERS)
        if r.status_code != 200:
            logger.warning(f"[Events] {source['name']}: HTTP {r.status_code}")
            return []
        feed = feedparser.parse(r.text)
    except Exception as e:
        logger.error(f"[Events] {source['name']}: {e}")
        return []

    if not feed.entries:
        logger.warning(f"[Events] {source['name']}: пустой RSS")
        return []

    items = []
    for entry in feed.entries:
        url = entry.get('link', '').strip()
        if not url or is_seen(url):
            continue

        raw_title = entry.get('title', '').strip()
        if not raw_title:
            continue

        # Парсим структурированный заголовок kultur-hamburg.de
        clean_title, date_str, category = _parse_kultur_title(raw_title)

        if _is_past_event(date_str):
            mark_seen(url, clean_title)  # используем clean_title для консистентного хеша
            continue

        # Дедупликация: одна выставка может идти несколько дней подряд —
        # каждый день отдельная запись с другим URL, но тем же clean_title.
        # Публикуем только первый анонс.
        if is_title_seen(clean_title):
            mark_seen(url, clean_title)
            logger.info(f"[Events] дубль по названию пропущен: «{clean_title[:60]}»")
            continue

        description = (entry.get('summary', '') or entry.get('description', '')).strip()
        description = BeautifulSoup(description, 'lxml').get_text(strip=True)[:500]

        # Если дата не нашлась в заголовке — ищем в published_parsed
        if not date_str:
            pub = entry.get('published_parsed')
            if pub:
                try:
                    date_str = datetime(*pub[:3]).strftime('%d.%m.%Y')
                except Exception:
                    pass

        location = entry.get('location', '') or 'Hamburg'
        item_type = 'event' if source.get('type') == 'event' else 'course'
        large = _is_large(clean_title, description)

        # Для курсов добавляем категорию к описанию если есть
        if category and item_type == 'course':
            description = f"{category}: {description}" if description else category

        items.append(_make_item(url, clean_title, description, date_str, location,
                                source['name'], large, item_type))
        mark_seen(url, clean_title)  # clean_title — стабильный хеш без даты

    if items:
        logger.info(f"[Events] {source['name']}: {len(items)} новых")
    return items


# -------------------------------------------------------
# Hamburg.de HTML (дополнительный источник)
# -------------------------------------------------------
def fetch_hamburg_de_html() -> list[dict]:
    url = 'https://www.hamburg.de/kultur/veranstaltungen'
    try:
        r = httpx.get(url, timeout=15, follow_redirects=True, headers=HEADERS)
        soup = BeautifulSoup(r.text, 'lxml')
    except Exception as e:
        logger.error(f'[Events] Hamburg.de HTML: {e}')
        return []

    items = []
    cards = (
        soup.select('.event-teaser') or
        soup.select('[class*="event"]') or
        soup.select('article')
    )[:20]

    for card in cards:
        a = card.find('a', href=True)
        if not a:
            continue
        href = a['href']
        if not href.startswith('http'):
            href = 'https://www.hamburg.de' + href
        if is_seen(href):
            continue

        title_tag = card.find(['h2', 'h3', 'h4'])
        title = title_tag.get_text(strip=True) if title_tag else ''
        if not title or len(title) < 5:
            continue

        desc_tag = card.find('p')
        description = desc_tag.get_text(strip=True) if desc_tag else ''

        date_tag = card.find(class_=lambda c: c and 'date' in str(c).lower())
        date = date_tag.get_text(strip=True) if date_tag else ''

        if _is_past_event(date):
            mark_seen(href, title)
            continue

        loc_tag = card.find(class_=lambda c: c and any(
            w in str(c).lower() for w in ('location', 'venue', 'ort')
        ))
        location = loc_tag.get_text(strip=True) if loc_tag else 'Hamburg'
        large = _is_large(title, description)

        items.append(_make_item(href, title, description, date, location, 'Hamburg.de', large))
        mark_seen(href, title)

    if items:
        logger.info(f'[Events] Hamburg.de HTML: {len(items)} новых')
    return items


def collect_all_events() -> list[dict]:
    items = []
    for source in EVENT_RSS_SOURCES:
        items.extend(fetch_kultur_hamburg(source))
    items.extend(fetch_hamburg_de_html())
    return items
