import os
import re
import time
import httpx
import logging
from dotenv import load_dotenv
from core.database import mark_published
from publishers.formatter import for_telegram

load_dotenv()
logger = logging.getLogger(__name__)

TOKEN = os.getenv('TELEGRAM_BOT_TOKEN')
CHANNEL = os.getenv('TELEGRAM_CHANNEL_ID')
API = f'https://api.telegram.org/bot{TOKEN}'


def _strip_html(text: str) -> str:
    """Fallback: убираем HTML теги для plain text отправки."""
    text = re.sub(r'<a href="[^"]+">([^<]+)</a>', r'\1', text)
    return re.sub(r'<[^>]+>', '', text)


def send(text: str, url: str = '', post_type: str = 'news') -> bool:
    if not TOKEN or not CHANNEL:
        logger.error('[TG] BOT_TOKEN или CHANNEL_ID не заданы')
        return False

    tg_text = for_telegram(text, url=url, post_type=post_type)
    if not tg_text.strip():
        logger.warning('[TG] пустой форматированный текст — публикация отменена')
        return False

    payload = {
        'chat_id': CHANNEL,
        'text': tg_text,
        'parse_mode': 'HTML',          # HTML надёжнее Markdown — нет проблем со скобками в URL
        'disable_web_page_preview': False,
    }

    for attempt in range(3):
        try:
            r = httpx.post(f'{API}/sendMessage', json=payload, timeout=15)
            data = r.json()

            if data.get('ok'):
                logger.info('[TG] пост отправлен')
                if url:
                    mark_published(url, 'telegram')
                return True

            err = data.get('description', '')
            logger.error(f'[TG] ошибка: {err}')

            if 'retry after' in err.lower():
                wait = int(re.search(r'\d+', err).group()) if re.search(r'\d+', err) else 30
                time.sleep(wait)
                continue

            # HTML не сработал — отправляем plain text без разметки
            if attempt == 0 and ('parse' in err.lower() or 'entity' in err.lower()):
                payload['parse_mode'] = None
                payload['text'] = _strip_html(tg_text)
                continue

            break

        except Exception as e:
            logger.error(f'[TG] попытка {attempt + 1}: {e}')
            time.sleep(3)

    return False
