import time
import logging
import re
from datetime import datetime, timezone, timedelta
from collectors.rss_collector import collect_all_news, mark_first_run_done
from collectors.events_collector import collect_all_events
from collectors.sources_config import (
    POLL_INTERVAL_NEWS, POLL_INTERVAL_EVENTS,
    MAX_POSTS_PER_CYCLE, PAUSE_BETWEEN_POSTS,
)
from core.llm_client import generate_news_post, generate_event_post
from core.database import cleanup_old
from publishers.telegram_publisher import send as tg_send
from publishers.facebook_publisher import post as fb_post

logger = logging.getLogger(__name__)

_last_event_check = 0
_last_cleanup = time.time()


def _hamburg_now() -> datetime:
    """Текущее время по Гамбургу (UTC+1/UTC+2)."""
    utc_now = datetime.now(timezone.utc)
    month = utc_now.month
    if 3 < month < 10:
        offset = 2
    elif month == 3 and utc_now.day >= 25:
        offset = 2
    elif month == 10 and utc_now.day < 25:
        offset = 2
    else:
        offset = 1
    return utc_now + timedelta(hours=offset)


def _publish(post_text: str, url: str, post_type: str = 'news') -> bool:
    tg_ok = tg_send(post_text, url=url, post_type=post_type)
    fb_ok = fb_post(post_text, url=url, post_type=post_type)
    results = (['TG'] if tg_ok else []) + (['FB'] if fb_ok else [])
    logger.info(f'[Publish] {", ".join(results) if results else "провал"}')
    return bool(results)


def _process_news(item: dict) -> bool:
    post_text, model = generate_news_post(
        title=item['title'],
        description=item.get('description', ''),
        url=item['url'],
    )
    if not post_text:
        logger.warning(f'[Scheduler] LLM пусто: {item["title"][:50]}')
        return False

    # Финальный safeguard: не публикуем news, если один из языков отсутствует.
    text_wo_tags = re.sub(r'#\w+', ' ', post_text)
    has_ru = bool(re.search(r'[а-яёА-ЯЁ]{4,}', text_wo_tags))
    has_de = bool(re.search(r'[a-zA-ZäöüÄÖÜß]{4,}', text_wo_tags))
    if not (has_ru and has_de):
        logger.warning(f'[Scheduler] news отклонен: нет двуязычности «{item["title"][:50]}»')
        return False

    ok = _publish(post_text, item['url'], post_type='news')
    if ok:
        # Логируем заголовок вместе с моделью для последующего анализа качества
        logger.info(f'[News|{model}] «{item["title"][:60]}»')
    return ok


def _process_event(item: dict) -> bool:
    """Все события публикуются напрямую — дайджест упразднён."""
    post_text, model = generate_event_post(
        title=item['title'],
        description=item.get('description', ''),
        url=item['url'],
        date=item.get('date', ''),
        location=item.get('location', 'Hamburg'),
    )
    if not post_text:
        logger.warning(f'[Scheduler] LLM пусто (event): {item["title"][:50]}')
        return False
    ok = _publish(post_text, item['url'], post_type='event')
    if ok:
        tag = 'Course' if item.get('type') == 'course' else 'Event'
        logger.info(f'[{tag}|{model}] «{item["title"][:60]}»')
    return ok


def run():
    global _last_event_check, _last_cleanup
    logger.info('[Scheduler] запущен — Hamburg News Bot')

    while True:
        try:
            now = time.time()

            # ── Новости ──────────────────────────────────────────────
            news_count = 0
            news = collect_all_news()
            for item in news:
                if news_count >= MAX_POSTS_PER_CYCLE:
                    logger.info(f'[Scheduler] лимит новостей {MAX_POSTS_PER_CYCLE}/цикл')
                    break
                if _process_news(item):
                    news_count += 1
                    time.sleep(PAUSE_BETWEEN_POSTS)

            mark_first_run_done()

            # ── Мероприятия: раз в час, без лимита ──────────────────
            if now - _last_event_check >= POLL_INTERVAL_EVENTS:
                events = collect_all_events()
                logger.info(f'[Scheduler] событий к публикации: {len(events)}')
                for item in events:
                    if _process_event(item):
                        time.sleep(PAUSE_BETWEEN_POSTS)
                _last_event_check = time.time()

            # ── Чистка БД раз в сутки ───────────────────────────────
            if now - _last_cleanup >= 86400:
                cleanup_old(days=14)
                _last_cleanup = time.time()
                logger.info('[Scheduler] БД очищена')

        except Exception as e:
            logger.error(f'[Scheduler] необработанная ошибка: {e}', exc_info=True)

        logger.info(f'[Scheduler] следующий цикл через {POLL_INTERVAL_NEWS // 60} мин')
        time.sleep(POLL_INTERVAL_NEWS)
