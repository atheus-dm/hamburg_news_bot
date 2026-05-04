import os
import time
import httpx
import logging
from dotenv import load_dotenv
from core.database import mark_published
from publishers.formatter import for_facebook

load_dotenv()
logger = logging.getLogger(__name__)

PAGE_ID = os.getenv('FACEBOOK_PAGE_ID')
TOKEN = os.getenv('FACEBOOK_PAGE_TOKEN')
API = 'https://graph.facebook.com/v19.0'


def post(text: str, url: str = '', post_type: str = 'news') -> bool:
    if not PAGE_ID or not TOKEN:
        logger.warning('[FB] PAGE_ID или TOKEN не заданы — пропускаю')
        return False

    fb_text, link = for_facebook(text, url=url, post_type=post_type)
    if not fb_text.strip():
        logger.warning('[FB] пустой форматированный текст — публикация отменена')
        return False

    # link передаётся отдельно → FB генерирует карточку с превью и фото
    payload = {
        'message': fb_text,
        'access_token': TOKEN,
    }
    if link:
        payload['link'] = link

    for attempt in range(3):
        try:
            r = httpx.post(
                f'{API}/{PAGE_ID}/feed',
                data=payload,
                timeout=15,
            )
            data = r.json()
            if 'id' in data:
                logger.info(f'[FB] пост опубликован: {data["id"]}')
                if url:
                    mark_published(url, 'facebook')
                return True
            else:
                logger.error(f'[FB] ошибка: {data}')
                break
        except Exception as e:
            logger.error(f'[FB] попытка {attempt + 1}: {e}')
            time.sleep(3)

    return False
