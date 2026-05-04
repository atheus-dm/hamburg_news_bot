import os
import re
import logging
from datetime import datetime, date, timezone
from dotenv import load_dotenv
import google.generativeai as genai
from groq import Groq
import httpx
from collectors.sources_config import BANNED_HASHTAGS

load_dotenv()
logger = logging.getLogger(__name__)

# -------------------------------------------------------
# Пул моделей — каскад по качеству: Gemini → Mistral → Groq
# -------------------------------------------------------
# Каскадный порядок: Gemini (лучшее качество, 40/день) →
# Mistral Small (безлимит, 6.67 req/s, основная рабочая) →
# Mistral Large (200B/мес, 1 req/s, качественный резерв) →
# Groq (1000/день, только если Mistral недоступен)
MODELS = [
    {'id': 'gemini-2.5-flash-lite',   'provider': 'gemini',  'rpd_limit': 20},
    {'id': 'gemini-2.5-flash',        'provider': 'gemini',  'rpd_limit': 20},
    {'id': 'mistral-small-2603',      'provider': 'mistral', 'rpd_limit': 999999,  'pause_ms': 300},
    {'id': 'mistral-large-2411',      'provider': 'mistral', 'rpd_limit': 999999,  'pause_ms': 2000},
    {'id': 'llama-3.3-70b-versatile', 'provider': 'groq',    'rpd_limit': 1000},
]

_usage: dict[str, int] = {m['id']: 0 for m in MODELS}
_usage_date: date = datetime.now(timezone.utc).date()
def _reset_if_new_day():
    global _usage, _usage_date
    today = datetime.now(timezone.utc).date()
    if today != _usage_date:
        _usage = {m['id']: 0 for m in MODELS}
        _usage_date = today
        logger.info('[LLM] счётчики сброшены — новый день')


def _mark_used(model_id: str):
    _usage[model_id] = _usage.get(model_id, 0) + 1


# -------------------------------------------------------
# Клиенты
# -------------------------------------------------------
genai.configure(api_key=os.getenv('GEMINI_API_KEY', ''))
_groq = Groq(api_key=os.getenv('GROQ_API_KEY', ''))
_mistral_key = os.getenv('MISTRAL_API_KEY', '')


# -------------------------------------------------------
# Промпты
# -------------------------------------------------------
NEWS_PROMPT = '''Ты — редактор городского Telegram-канала «Moin Hamburg» с 50 000 подписчиков.
Пишешь для жителей Гамбурга на русском и немецком.

Напиши ТОЛЬКО сам пост, без пояснений:

[эмодзи] [2-3 предложения на русском.] [Читать подробнее](url)

[2-3 предложения на немецком.] [Mehr erfahren](url)

#хэштеги

════ СТИЛЬ ════
Пиши как редактор живого городского канала, не как новостное агентство.
Читатель листает ленту и у тебя 2 секунды чтобы его зацепить.

Три главных принципа:
1. ПЕРВОЕ ПРЕДЛОЖЕНИЕ = крючок. Конкретный факт, цифра, последствие для жителей.
   Не "В Гамбурге обсуждают X" → а сразу суть: что решили, что случилось, что изменится.
2. ВТОРОЕ ПРЕДЛОЖЕНИЕ = контекст или "почему это важно".
3. НЕТ ВОДЫ: запрещены "стало известно", "сообщается", "эксперты считают",
   "тревожный инцидент", "вызвал широкий резонанс", "не на шутку взволновал".

════ ЕСЛИ ОПИСАНИЕ СКУДНОЕ ════
Иногда RSS даёт только заголовок без деталей.
В таком случае: напиши честный пост по заголовку — что за тема, почему актуальна для Гамбурга.
Не додумывай факты и цифры которых нет в данных.

════ ТЕХНИЧЕСКИЕ ПРАВИЛА ════
- Один эмодзи в начале RU блока, больше нигде
- Ссылка ТОЛЬКО в конце блока: [Читать подробнее](url) и [Mehr erfahren](url)
- Между RU и DE: одна пустая строка
- DE блок — переосмысление, НЕ дословный перевод
- Хэштеги: #Hamburg #HamburgNews #Гамбург + 3-4 тематических без пробелов
- Грамматика RU: согласование рода/числа/падежа, не менять подлежащее и дополнение
- Запрет английских слов в русском блоке: все слова в русском блоке ТОЛЬКО на русском языке; слова вроде testified/confirmed/ruling запрещены, используй русские аналоги
- Все слова в немецком блоке ТОЛЬКО на немецком языке
- Запрет выдумывать год: год разрешён только если явно указан в URL или в заголовке исходной новости; иначе год не писать
- Топонимы: Hamburg→Гамбург, Harburg→Харбург, Lüneburg→Люнебург, Altona→Альтона
- Аббревиатуры: HVV, HSV, NDR, TÜV — без изменений; FSME→"FSME (клещевой энцефалит)"

Эмодзи:
🚨 ЧП | 🚇 транспорт | 🏗 стройка | 🌊 погода | 🎭 культура | ⚽ спорт
💰 экономика | 🏛 политика | 🚔 полиция | 🔥 пожар | ✈️ аэропорт | 🏥 медицина | 📰 общее

Данные:
Заголовок: {title}
Описание: {description}
URL: {url}
'''


EVENT_PROMPT = '''Ты — редактор Telegram-канала «Moin Hamburg». Напиши анонс события или курса.

Напиши пост строго в этом формате (только сам пост, без заголовков и пояснений):

📅 [дата на русском если известна], [место]
[2-3 предложения на русском. Что за событие, почему интересно, цена если есть.]
🎟 [якорь](url)

📅 [дата на немецком если известна], [место]
[2-3 предложения на немецком.]
🎟 [якорь](url)

#хэштеги

Правила выбора якоря для 🎟:
- Если нужна регистрация или покупка билета → [Зарегистрироваться](url) для RU, [Anmelden](url) для DE
- Если вход свободный или регистрация не нужна → [Подробнее](url) для RU, [Mehr erfahren](url) для DE
- 🎟 ставить ВСЕГДА в обоих блоках

Другие правила:
- Только эмодзи 📅 и 🎟 — никаких других
- Если дата неизвестна — строку 📅 пропустить
- Между RU-блоком и DE-блоком — одна пустая строка
- URL в тексте не использовать — только через 🎟
- Грамматику русского проверить

Пример 1 (с регистрацией):
📅 17 апреля, 14:30, Zinnschmelze, Гамбург
Курс танцев для детей 2–4 лет. Малыши учатся двигаться и развивают чувство ритма. Вход свободный.
🎟 [Зарегистрироваться](https://kultur-hamburg.de/beispiel)

📅 17.04., 14:30 Uhr, Zinnschmelze, Hamburg
Tanzkurs für Kinder von 2–4 Jahren. Kleine Tänzer toben sich aus. Eintritt frei.
🎟 [Anmelden](https://kultur-hamburg.de/beispiel)

#Hamburg #HamburgEvents #Гамбург #Kindertanz

Пример 2 (вход свободный):
📅 20 апреля, Kunsthalle, Гамбург
Выставка современного искусства — работы молодых художников Гамбурга. Вход свободный.
🎟 [Подробнее](https://kunsthalle.de/beispiel)

📅 20.04., Kunsthalle, Hamburg
Ausstellung zeitgenössischer Kunst in der Hamburger Kunsthalle. Eintritt frei.
🎟 [Mehr erfahren](https://kunsthalle.de/beispiel)

#Hamburg #HamburgEvents #Гамбург #Ausstellung

Название: {title}
Описание: {description}
Дата: {date}
Место: {location}
URL: {url}
'''


# -------------------------------------------------------
# Постобработка
# -------------------------------------------------------
def _clean(text: str) -> str:
    # Удаляем артефакты "ЧП/авария |" в начале
    text = re.sub(r'^[\w/]+\s*\|\s*[\w/]+\s*\n', '', text)
    # Удаляем строки с декоративными разделителями которые LLM копирует из промпта
    text = re.sub(r'^[━=\-]{3,}[^\n]*[━=\-]{3,}\s*\n?', '', text, flags=re.MULTILINE)
    text = re.sub(r'^\*{3,}[^\n]*\*{3,}\s*\n?', '', text, flags=re.MULTILINE)
    # Нормализуем пустые строки
    text = re.sub(r'\n{3,}', '\n\n', text)
    return text.strip()


def _filter_hashtags(text: str) -> str:
    def check(m):
        tag = m.group(1)
        if tag.lower().rstrip('_') in BANNED_HASHTAGS:
            return ''
        return '#' + tag
    return re.sub(r'#(\w+)', check, text)


def _ensure_url(text: str, url: str) -> str:
    if not url or 'http' in text:
        return text
    lines = text.split('\n')
    for i, line in enumerate(lines):
        if line.strip().startswith('#'):
            lines.insert(i, f'→ {url}\n')
            return '\n'.join(lines)
    return text + f'\n→ {url}'


def _validate(text: str) -> bool:
    # Удаляем хэштеги/ссылки, чтобы #Гамбург не считался RU-блоком.
    cleaned = re.sub(r'https?://\S+', ' ', text)
    cleaned = re.sub(r'#\w+', ' ', cleaned)
    cleaned = re.sub(r'\[([^\]]+)\]\([^)]+\)', r'\1', cleaned)

    parts = [p.strip() for p in cleaned.split('\n\n') if p.strip()]
    if len(parts) < 2:
        return False

    ru_blocks = 0
    de_blocks = 0
    for part in parts:
        if part.startswith('#'):
            continue
        has_ru = bool(re.search(r'[а-яёА-ЯЁ]{4,}', part))
        has_de = bool(re.search(r'[a-zA-ZäöüÄÖÜß]{4,}', part))
        if has_ru:
            ru_blocks += 1
        if has_de and not has_ru:
            de_blocks += 1

    return ru_blocks >= 1 and de_blocks >= 1


def _postprocess(text: str, url: str = '') -> str | None:
    text = _clean(text)
    text = _filter_hashtags(text)
    # _ensure_url убран: для news форматтер сам вставляет "Читать подробнее" через
    # _normalize_news_links_tg. Если оставить _ensure_url — появляется голая стрелка "→ url"
    # когда LLM не вставил http в текст.
    if not _validate(text):
        logger.warning('[LLM] пост не прошёл валидацию (нет RU или DE блока)')
        return None
    return text


# -------------------------------------------------------
# API вызовы
# -------------------------------------------------------
def _call_gemini(model_id: str, prompt: str) -> str | None:
    try:
        m = genai.GenerativeModel(model_id)
        r = m.generate_content(prompt)
        _mark_used(model_id)
        return r.text.strip()
    except Exception as e:
        msg = str(e)
        if '429' in msg:
            logger.warning(f'[Gemini:{model_id}] лимит RPM/RPD')
        else:
            logger.warning(f'[Gemini:{model_id}] ошибка: {msg[:100]}')
        return None


def _call_mistral(model_id: str, prompt: str, pause_ms: int = 300) -> str | None:
    if not _mistral_key:
        return None
    # Пауза перед запросом: 2x от минимального интервала модели
    if pause_ms:
        import time as _time
        _time.sleep(pause_ms / 1000)
    try:
        r = httpx.post(
            'https://api.mistral.ai/v1/chat/completions',
            headers={
                'Authorization': f'Bearer {_mistral_key}',
                'Content-Type': 'application/json',
            },
            json={
                'model': model_id,
                'messages': [{'role': 'user', 'content': prompt}],
                'max_tokens': 1200,
                'temperature': 0.6,
            },
            timeout=30,
        )
        if r.status_code == 429:
            logger.warning(f'[Mistral:{model_id}] лимит 429')
            return None
        r.raise_for_status()
        _mark_used(model_id)
        return r.json()['choices'][0]['message']['content'].strip()
    except Exception as e:
        logger.warning(f'[Mistral:{model_id}] ошибка: {str(e)[:100]}')
        return None


def _call_groq(model_id: str, prompt: str) -> str | None:
    for attempt in range(2):  # при 429 ждём 60с и пробуем ещё раз
        try:
            r = _groq.chat.completions.create(
                model=model_id,
                messages=[{'role': 'user', 'content': prompt}],
                max_tokens=1200,
                temperature=0.6,
            )
            _mark_used(model_id)
            return r.choices[0].message.content.strip()
        except Exception as e:
            msg = str(e)
            if '429' in msg:
                if attempt == 0:
                    import time as _time
                    logger.warning(f'[Groq:{model_id}] лимит 429 — жду 60с')
                    _time.sleep(60)
                else:
                    logger.warning(f'[Groq:{model_id}] лимит 429 — пропускаю')
            else:
                logger.warning(f'[Groq:{model_id}] ошибка: {msg[:100]}')
                return None
    return None


def _generate(prompt: str, url: str = '') -> tuple[str, str] | tuple[None, None]:
    """
    Каскадная генерация: Gemini → Mistral Small → Mistral Large → Groq.
    При исчерпании лимита или ошибке — следующий провайдер.
    Возвращает (текст, метка_модели) или (None, None).
    """
    _reset_if_new_day()

    for model in MODELS:
        model_id = model['id']

        if _usage[model_id] >= model['rpd_limit']:
            continue

        provider = model['provider']
        pause_ms = model.get('pause_ms', 0)

        if provider == 'gemini':
            raw = _call_gemini(model_id, prompt)
        elif provider == 'mistral':
            raw = _call_mistral(model_id, prompt, pause_ms=pause_ms)
        elif provider == 'groq':
            raw = _call_groq(model_id, prompt)
        else:
            continue

        if raw:
            result = _postprocess(raw, url)
            if result:
                limit_str = str(model["rpd_limit"]) if model["rpd_limit"] < 100000 else "∞"
                logger.info(f'[LLM] {provider}:{model_id} ({_usage[model_id]}/{limit_str})')
                return result, f'{provider}:{model_id}'
            logger.warning(f'[LLM] {provider}:{model_id} — валидация не пройдена')

    logger.error('[LLM] все провайдеры недоступны')
    return None, None


# -------------------------------------------------------
# Публичные функции — возвращают (текст, метка_модели)
# -------------------------------------------------------
def generate_news_post(title: str, description: str, url: str) -> tuple[str, str] | tuple[None, None]:
    prompt = NEWS_PROMPT.format(
        title=title,
        description=description[:700],
        url=url,
    )
    return _generate(prompt, url)


def generate_event_post(
    title: str, description: str, url: str,
    date: str = '', location: str = 'Hamburg',
) -> tuple[str, str] | tuple[None, None]:
    prompt = EVENT_PROMPT.format(
        title=title,
        description=description[:700],
        url=url,
        date=date or '',
        location=location or 'Hamburg',
    )
    return _generate(prompt, url='')
