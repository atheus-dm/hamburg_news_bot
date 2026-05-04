import sqlite3
import hashlib
import os
import re
from datetime import datetime, timedelta

DB_PATH = os.path.join(os.path.dirname(__file__), '..', 'data', 'seen.db')
_SEMANTIC_EXCLUDE = {'hamburg', 'гамбург', 'polizei'}


def get_connection():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
    with get_connection() as conn:
        conn.execute('''
            CREATE TABLE IF NOT EXISTS seen_items (
                url_hash    TEXT PRIMARY KEY,
                url         TEXT NOT NULL,
                title       TEXT,
                title_hash  TEXT,
                seen_at     TEXT NOT NULL
            )
        ''')
        # Миграция: добавляем title_hash если колонки нет
        try:
            conn.execute('ALTER TABLE seen_items ADD COLUMN title_hash TEXT')
        except Exception:
            pass
        conn.execute('''
            CREATE INDEX IF NOT EXISTS idx_title_hash ON seen_items(title_hash)
        ''')
        conn.execute('''
            CREATE TABLE IF NOT EXISTS published_posts (
                id           INTEGER PRIMARY KEY AUTOINCREMENT,
                url_hash     TEXT NOT NULL,
                platform     TEXT NOT NULL,
                published_at TEXT NOT NULL
            )
        ''')
        conn.commit()


def _hash(url: str) -> str:
    return hashlib.md5(url.strip().encode()).hexdigest()


def _title_hash(title: str) -> str:
    """Нормализует заголовок и хеширует для межцикловой дедупликации."""
    normalized = re.sub(r'[^\w]', '', title.lower())
    if len(normalized) < 15:
        return ''  # слишком короткий — не дедуплицируем
    return hashlib.md5(normalized.encode()).hexdigest()


def is_seen(url: str) -> bool:
    with get_connection() as conn:
        row = conn.execute(
            'SELECT 1 FROM seen_items WHERE url_hash = ?', (_hash(url),)
        ).fetchone()
    return row is not None


def is_title_seen(title: str) -> bool:
    """Проверяет был ли заголовок уже опубликован (из любого источника, любого цикла)."""
    th = _title_hash(title)
    if not th:
        return False
    with get_connection() as conn:
        row = conn.execute(
            'SELECT 1 FROM seen_items WHERE title_hash = ?', (th,)
        ).fetchone()
    return row is not None


def _extract_keywords(text: str) -> set[str]:
    words = re.findall(r'[a-zA-Zа-яА-ЯёЁäöüÄÖÜß]{4,}', (text or '').lower())
    return {w for w in words if w not in _SEMANTIC_EXCLUDE}


def is_semantic_recent_duplicate(
    title: str,
    description: str = '',
    hours: int = 4,
    min_overlap: int = 2,
) -> bool:
    """
    Лёгкая семантическая дедупликация:
    - смотрим окно последних `hours` часов,
    - считаем дубликатом при >= `min_overlap` совпадающих ключевых слов.
    """
    current_keywords = _extract_keywords(f'{title} {description[:300]}')
    if len(current_keywords) < min_overlap:
        return False

    cutoff = (datetime.utcnow() - timedelta(hours=hours)).isoformat()
    with get_connection() as conn:
        rows = conn.execute(
            '''
            SELECT title
            FROM seen_items
            WHERE seen_at >= ? AND title IS NOT NULL AND title != ''
            ORDER BY seen_at DESC
            LIMIT 300
            ''',
            (cutoff,),
        ).fetchall()

    for row in rows:
        prev_keywords = _extract_keywords(row['title'])
        if len(current_keywords & prev_keywords) >= min_overlap:
            return True
    return False


def mark_seen(url: str, title: str = ''):
    now = datetime.utcnow().isoformat()
    th = _title_hash(title) if title else None
    with get_connection() as conn:
        conn.execute(
            'INSERT OR IGNORE INTO seen_items (url_hash, url, title, title_hash, seen_at) VALUES (?,?,?,?,?)',
            (_hash(url), url, title, th, now)
        )
        conn.commit()


def mark_published(url: str, platform: str):
    now = datetime.utcnow().isoformat()
    with get_connection() as conn:
        conn.execute(
            'INSERT INTO published_posts (url_hash, platform, published_at) VALUES (?,?,?)',
            (_hash(url), platform, now)
        )
        conn.commit()


def cleanup_old(days: int = 14):
    cutoff = (datetime.utcnow() - timedelta(days=days)).isoformat()
    with get_connection() as conn:
        conn.execute('DELETE FROM seen_items WHERE seen_at < ?', (cutoff,))
        conn.commit()
