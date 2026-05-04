"""
Форматирование постов для Telegram и Facebook.

post_type:
  'news'   — новостной пост
  'event'  — мероприятие (анонс)
  'digest' — дайджест категории

Telegram (parse_mode=HTML):
  MD-ссылки [текст](url) → <a href="url">текст</a>

Facebook (plain text):
  Все ссылки убираются, текст остаётся чистым.
  URL для новостей/событий передаётся параметром link → FB рисует карточку.
  Дайджест — без link параметра (много разных URL).
"""
import re
import html as html_lib

MD_LINK_RE = re.compile(
    r'\[([^\]]+)\]\((https?://(?:[^()]|\([^()]*\))*)\)'
)

# Фраза про ссылку под постом для FB-событий
FB_EVENT_LINK_RU = 'Вся информация и запись — по ссылке под постом.'
FB_EVENT_LINK_DE = 'Alle Details und Anmeldung — über den Link unten.'

# Словарь неправильных транслитераций топонимов → правильные варианты.
# Слабые модели транслитерируют немецкие буквы напрямую вместо устоявшихся
# русских форм (Hamburg→Хамбург вместо Гамбург, Harburg→Гарбург и т.д.)
_TOPONYM_FIXES: list[tuple[str, str]] = [
    # Hamburg
    (r'\bХамбург\b',      'Гамбург'),
    (r'\bХамбурге\b',     'Гамбурге'),
    (r'\bХамбурга\b',     'Гамбурга'),
    (r'\bХамбургу\b',     'Гамбургу'),
    (r'\bХамбургом\b',    'Гамбургом'),
    # Harburg
    (r'\bГарбург\b',      'Харбург'),
    (r'\bГарбурге\b',     'Харбурге'),
    (r'\bГарбурга\b',     'Харбурга'),
    # Altona
    (r'\bАлтона\b',       'Альтона'),
    (r'\bАлтоне\b',       'Альтоне'),
    (r'\bАлтоны\b',       'Альтоны'),
    # Wandsbek
    (r'\bВандсбек\b',     'Вандсбек'),
    # Bergedorf — обычно правильно, но на всякий случай
    (r'\bБергедорф\b',    'Бергедорф'),
    # Lüneburg
    (r'\bЛюнебург\b',     'Люнебург'),
    (r'\bЛунебург\b',     'Люнебург'),
    (r'\bЛюнебурге\b',    'Люнебурге'),
    # Eimsbüttel
    (r'\bАймсбюттель\b',  'Эймсбюттель'),
    (r'\bЭймсбюттел\b',   'Эймсбюттель'),
    # Elbe
    (r'\bЭльбе\b',        'Эльбе'),
    (r'\bЭлбе\b',         'Эльбе'),
]

# Компилируем один раз
_TOPONYM_PATTERNS = [(re.compile(pat), repl) for pat, repl in _TOPONYM_FIXES]

# Плохие хэштеги которые слабые модели генерируют вместо правильных.
# Ключ — паттерн для re.sub, значение — замена.
_BAD_HASHTAG_FIXES: list[tuple[str, str]] = [
    (r'#[Gg]amburg\b',    '#Hamburg'),
    (r'#[Gg]arburg\b',    '#Harburg'),
    (r'#[Hh]amburg\b',    '#Hamburg'),   # правильный — оставляем
    (r'#[Gg]amburge?\b',  '#Hamburg'),
    (r'#Gamburg\w*',      '#Hamburg'),
    (r'#Garburg\w*',      '#Harburg'),
    (r'#Altona\b',        '#Altona'),    # правильный
]
_BAD_HASHTAG_PATTERNS = [
    (re.compile(r'#[Gg]amburg\b'),   '#Hamburg'),
    (re.compile(r'#[Gg]arburg\b'),   '#Harburg'),
    (re.compile(r'#Gamburg\w*'),     '#Hamburg'),
    (re.compile(r'#Garburg\w*'),     '#Harburg'),
]


def _fix_toponyms(text: str) -> str:
    """
    Исправляет неправильные транслитерации топонимов в русском тексте
    и плохие хэштеги от слабых моделей.
    Работает поверх LLM-вывода — независимо от модели.
    """
    for pattern, replacement in _TOPONYM_PATTERNS:
        text = pattern.sub(replacement, text)
    for pattern, replacement in _BAD_HASHTAG_PATTERNS:
        text = pattern.sub(replacement, text)
    return text


# -------------------------------------------------------
# Утилиты
# -------------------------------------------------------

def _extract_first_url(text: str) -> str:
    m = MD_LINK_RE.search(text)
    if m:
        return m.group(2)
    m = re.search(r'https?://\S+', text)
    return m.group(0) if m else ''


def _clean_literal_placeholders(text: str) -> str:
    for pat in (r'\[пустая строка\]', r'\[blank line\]', r'\[empty line\]',
                r'\[leerzeile\]', r'\[leere zeile\]'):
        text = re.sub(pat, '', text, flags=re.IGNORECASE)
    # Удаляем строки-артефакты вида ": тыц", ". hier", ": ссылка"
    text = re.sub(r'^\s*[:.]\s*\w+\s*$', '', text, flags=re.IGNORECASE | re.MULTILINE)
    # Удаляем строки из одних скобок/пунктуации
    text = re.sub(r'^\s*[\(\)\[\]\{\}]+\s*$', '', text, flags=re.MULTILINE)
    text = re.sub(r'^\s*[:.\-—]+\s*$', '', text, flags=re.MULTILINE)
    return text


def _fix_hashtags_tg(text: str) -> str:
    """Пробел между слипшимися тегами, trailing underscore, дубли после топоним-фикса."""
    text = re.sub(r'([^\s\n])#', r'\1 #', text)
    text = re.sub(r'#(\w+)', lambda m: '#' + m.group(1).rstrip('_'), text)
    # Дедуплицируем строки с хэштегами
    def dedup_line(line: str) -> str:
        if not line.strip().startswith('#'):
            return line
        seen: set[str] = set()
        result = []
        for tag in line.split():
            if tag.lower() not in seen:
                seen.add(tag.lower())
                result.append(tag)
        return ' '.join(result)
    return '\n'.join(dedup_line(l) for l in text.split('\n'))


def _fix_hashtags_fb(text: str, max_tags: int = 2) -> str:
    text = re.sub(r'([^\s\n])#', r'\1 #', text)
    all_tags = re.findall(r'#\w+', text)
    text = re.sub(r'#\w+', '', text).rstrip()

    if not all_tags:
        return text

    priority = {'#hamburg', '#гамбург'}
    keep: list[str] = []
    for tag in all_tags:
        clean = tag.rstrip('_')
        if clean.lower() in priority and clean not in keep:
            keep.append(clean)
    for tag in all_tags:
        clean = tag.rstrip('_')
        if len(keep) >= max_tags:
            break
        if clean not in keep:
            keep.append(clean)

    if keep:
        text = text.rstrip() + '\n\n' + ' '.join(keep[:max_tags])
    return text


def _ensure_block_separator(text: str) -> str:
    """Гарантирует пустую строку между RU и DE блоками."""
    lines = text.split('\n')
    result = []
    seen_cyrillic = False
    found_de = False

    for line in lines:
        stripped = line.strip()

        if not seen_cyrillic:
            if re.search(r'[а-яёА-ЯЁ]', stripped):
                seen_cyrillic = True
            result.append(line)
            continue

        if not found_de and stripped:
            is_hashtag = stripped.startswith('#')
            has_cyrillic = bool(re.search(r'[а-яёА-ЯЁ]', stripped))
            has_latin = bool(re.search(r'[a-zA-ZäöüÄÖÜß]{3,}', stripped))
            is_date_line = stripped.startswith('\U0001f4c5')  # 📅

            if not has_cyrillic and not is_hashtag and (has_latin or is_date_line):
                if result and result[-1].strip():
                    result.append('')
                found_de = True

        result.append(line)

    return '\n'.join(result)


def _fix_leading_news_emoji_line(text: str) -> str:
    """
    Если LLM дал эмодзи отдельной строкой, склеиваем с первой RU-строкой:
    "🏗\\n\\nТекст" -> "🏗 Текст".
    """
    news_emoji = '🚨🚇🏗🌊🎭⚽💰🏛🚔🔥✈️🏥📰'
    text = re.sub(
        rf'^\s*([{news_emoji}])\s*\n+\s*',
        r'\1 ',
        text,
        flags=re.MULTILINE,
    )
    return text


def _merge_news_language_blocks(text: str) -> str:
    """
    Склеивает несколько RU/DE абзацев в один блок на язык.
    Это предотвращает ситуацию, когда после "Читать подробнее/Mehr erfahren"
    остаётся лишний абзац текста.
    """
    text = _ensure_block_separator(text)
    parts = [p.strip() for p in re.split(r'\n{2,}', text) if p.strip()]
    ru_parts: list[str] = []
    de_parts: list[str] = []
    tags_parts: list[str] = []
    other_parts: list[str] = []

    de_started = False
    for part in parts:
        if part.startswith('#'):
            tags_parts.append(part)
            continue
        has_cyr = bool(re.search(r'[а-яёА-ЯЁ]{3,}', part))
        has_lat = bool(re.search(r'[a-zA-ZäöüÄÖÜß]{3,}', part))

        if has_cyr:
            ru_parts.append(part)
            continue
        if has_lat:
            de_started = True
            de_parts.append(part)
            continue

        # Нейтральные куски прилипают к текущему языковому блоку.
        if de_started:
            de_parts.append(part)
        elif ru_parts:
            ru_parts.append(part)
        else:
            other_parts.append(part)

    result_parts: list[str] = []
    if other_parts:
        result_parts.append(' '.join(other_parts))
    if ru_parts:
        result_parts.append(' '.join(ru_parts))
    if de_parts:
        result_parts.append(' '.join(de_parts))
    result_parts.extend(tags_parts)
    return '\n\n'.join(p for p in result_parts if p.strip())


def _split_news_blocks(text: str) -> tuple[str, str, str]:
    """Возвращает (ru_block, de_block, hashtags_block)."""
    parts = [p.strip() for p in re.split(r'\n{2,}', text) if p.strip()]
    ru_parts: list[str] = []
    de_parts: list[str] = []
    tag_parts: list[str] = []

    for part in parts:
        if part.startswith('#'):
            tag_parts.append(part)
            continue
        has_cyr = bool(re.search(r'[а-яёА-ЯЁ]{3,}', part))
        has_lat = bool(re.search(r'[a-zA-ZäöüÄÖÜß]{3,}', part))
        if has_cyr:
            ru_parts.append(part)
        elif has_lat:
            de_parts.append(part)

    return ' '.join(ru_parts).strip(), ' '.join(de_parts).strip(), '\n'.join(tag_parts).strip()


def _has_bilingual_news_blocks(text: str) -> bool:
    ru_block, de_block, _ = _split_news_blocks(text)
    return bool(ru_block and de_block)


# -------------------------------------------------------
# Нормализация новостных ссылок для TG
# -------------------------------------------------------

def _normalize_news_links_tg(text: str, url: str) -> str:
    """
    Убирает все ссылки из текста и вставляет ровно одну в конец каждого блока:
    RU → <a href="url">Читать подробнее</a>
    DE → <a href="url">Mehr erfahren</a>
    """
    if not url:
        return text

    text = MD_LINK_RE.sub(r'\1', text)
    text = re.sub(r'https?://\S+', '', text)
    # Убираем текстовые якоря ссылок (которые LLM пишет как обычный текст)
    for pat in (r'\[?Читать подробнее\.?\]?', r'\[?Mehr erfahren\.?\]?',
                r'\[?Weiterlesen\.?\]?', r'\[?Подробнее\.?\]?'):
        text = re.sub(pat, '', text, flags=re.IGNORECASE)
    # Убираем строки-артефакты: одиночные слова-якоря которые LLM вставляет после ссылки
    # Примеры: строка содержит только "тут", "hier", "здесь", ":", "—" и т.п.
    text = re.sub(r'^\s*(тут|hier|здесь|here|ссылка|link|подробнее|mehr)\s*$',
                  '', text, flags=re.IGNORECASE | re.MULTILINE)
    # Убираем строки из одного знака препинания (двоеточие, тире, точка)
    text = re.sub(r'^\s*[:\-—\.]\s*$', '', text, flags=re.MULTILINE)
    # Убираем строки-обломки скобок после удаления URL: "(", ")", "()"
    text = re.sub(r'^\s*[\(\)\[\]\{\}]+\s*$', '', text, flags=re.MULTILINE)
    text = re.sub(r'^\s*\(\s*\)\s*$', '', text, flags=re.MULTILINE)
    # Убираем висячие скобки в конце строк
    text = re.sub(r'\s*[\(\[]\s*$', '', text, flags=re.MULTILINE)
    text = re.sub(r'^\s*[\)\]]\s*', '', text, flags=re.MULTILINE)
    # Убираем строки-разделители которые LLM добавляет между блоками
    text = re.sub(r'^\s*---+\s*$', '', text, flags=re.MULTILINE)
    text = re.sub(r'^\s*===+\s*$', '', text, flags=re.MULTILINE)
    # Убираем стрелку → если она осталась
    text = re.sub(r'→\s*\S*', '', text)
    text = _fix_leading_news_emoji_line(text)
    text = _merge_news_language_blocks(text)
    text = re.sub(r'[ \t]+', ' ', text)
    text = re.sub(r' *\n', '\n', text)
    text = re.sub(r'\n{3,}', '\n\n', text)
    text = text.strip()

    # Ограничиваем каждый абзац 3 предложениями.
    # Mistral/Groq иногда добавляют лишнее предложение после ссылки —
    # оно попадает в тот же блок и отображается после "Читать подробнее".
    def _trim_to_sentences(paragraph: str, max_sent: int = 3) -> str:
        if paragraph.strip().startswith('#'):
            return paragraph
        # Разбиваем по окончаниям предложений, сохраняем разделители
        parts = re.split(r'(?<=[.!?])\s+', paragraph.strip())
        return ' '.join(parts[:max_sent])

    ru_block, de_block, tags_block = _split_news_blocks(text)
    ru_link = f'<a href="{url}">Читать подробнее</a>'
    de_link = f'<a href="{url}">Mehr erfahren</a>'
    result_blocks: list[str] = []

    if ru_block:
        ru_block = _trim_to_sentences(ru_block).rstrip() + ' ' + ru_link
        result_blocks.append(ru_block)
    if de_block:
        de_block = _trim_to_sentences(de_block).rstrip() + ' ' + de_link
        result_blocks.append(de_block)
    if tags_block:
        result_blocks.append(tags_block)

    return '\n\n'.join(result_blocks)


# -------------------------------------------------------
# Синхронизация 🎟 между RU и DE блоками событий
# -------------------------------------------------------

def _sync_ticket_links(text: str) -> str:
    """
    Если 🎟 есть только в одном блоке — добавляем в другой.
    Определяем тип ссылки по тексту якоря:
    - "Зарегистрироваться" → зеркалим как "Anmelden"
    - "Подробнее" / "Mehr erfahren" → зеркалим соответственно
    """
    ticket_lines = re.findall(r'🎟[^\n]+', text)
    if not ticket_lines or len(ticket_lines) >= 2:
        return text

    ticket_line = ticket_lines[0]
    url_match = MD_LINK_RE.search(ticket_line)
    if not url_match:
        bare = re.search(r'https?://\S+', ticket_line)
        ticket_url = bare.group(0).rstrip(')') if bare else None
    else:
        ticket_url = url_match.group(2)
    if not ticket_url:
        return text

    # Определяем тип якоря по тексту
    anchor_text = url_match.group(1) if url_match else ''
    anchor_lower = anchor_text.lower()
    if 'зарегистрироваться' in anchor_lower or 'регистрац' in anchor_lower:
        new_ru = f'🎟 [Зарегистрироваться]({ticket_url})'
        new_de = f'🎟 [Anmelden]({ticket_url})'
    else:
        new_ru = f'🎟 [Подробнее]({ticket_url})'
        new_de = f'🎟 [Mehr erfahren]({ticket_url})'

    lines = text.split('\n')
    ticket_idx = next((i for i, l in enumerate(lines) if '🎟' in l), None)
    if ticket_idx is None:
        return text

    context = ' '.join(lines[max(0, ticket_idx - 3):ticket_idx])
    has_cyrillic = bool(re.search(r'[а-яёА-ЯЁ]', context))

    if has_cyrillic:
        _insert_ticket(lines, new_de, target='de')
    else:
        _insert_ticket(lines, new_ru, target='ru')

    return '\n'.join(lines)


def _insert_ticket(lines: list[str], new_line: str, target: str) -> None:
    if target == 'ru':
        in_ru = False
        for i, line in enumerate(lines):
            if re.search(r'[а-яёА-ЯЁ]', line):
                in_ru = True
            if in_ru and line.strip() == '':
                lines.insert(i, new_line)
                return
        for i, line in enumerate(lines):
            if line.strip().startswith('#'):
                lines.insert(i, new_line)
                return
        lines.append(new_line)
    elif target == 'de':
        last_de_idx = None
        for i, line in enumerate(lines):
            stripped = line.strip()
            if stripped and not stripped.startswith('#') and not re.search(r'[а-яёА-ЯЁ]', stripped):
                last_de_idx = i
        if last_de_idx is not None:
            lines.insert(last_de_idx + 1, new_line)
        else:
            for i, line in enumerate(lines):
                if line.strip().startswith('#'):
                    lines.insert(i, new_line)
                    return
            lines.append(new_line)


# -------------------------------------------------------
# Telegram
# -------------------------------------------------------

def for_telegram(text: str, url: str = '', post_type: str = 'news') -> str:
    text = _clean_literal_placeholders(text)
    text = _fix_toponyms(text)  # исправляем топонимы независимо от модели
    text = _ensure_block_separator(text)

    if post_type == 'news':
        if not _has_bilingual_news_blocks(text):
            return ''
        text = _normalize_news_links_tg(text, url)

    elif post_type == 'event':
        # Убираем голые URL-заглушки
        text = re.sub(r'→\s*https?://\S+', '', text)
        # Синхронизируем 🎟 между блоками (пока MD-формат)
        text = _sync_ticket_links(text)
        # Конвертируем MD → HTML
        def md_to_html(m):
            link_text = html_lib.escape(m.group(1))
            link_url = m.group(2)
            return f'<a href="{link_url}">{link_text}</a>'
        text = MD_LINK_RE.sub(md_to_html, text)
        # Fallback: если нет ни одного URL — добавляем Подробнее
        if url and 'http' not in text:
            lines = text.split('\n')
            for i, line in enumerate(lines):
                if line.strip().startswith('#'):
                    lines.insert(i, f'🎟 <a href="{url}">Подробнее</a>\n')
                    break
            else:
                lines.append(f'🎟 <a href="{url}">Подробнее</a>')
            text = '\n'.join(lines)

    elif post_type == 'digest':
        # Дайджест: просто конвертируем MD → HTML, не трогаем структуру
        def md_to_html_digest(m):
            link_text = html_lib.escape(m.group(1))
            link_url = m.group(2)
            return f'<a href="{link_url}">{link_text}</a>'
        text = MD_LINK_RE.sub(md_to_html_digest, text)

    # Убираем остатки Markdown
    text = text.replace('**', '').replace('`', '')
    text = _fix_hashtags_tg(text)
    text = re.sub(r'\n{3,}', '\n\n', text)
    return text.strip()


# -------------------------------------------------------
# Facebook
# -------------------------------------------------------

def for_facebook(text: str, url: str = '', post_type: str = 'news') -> tuple[str, str]:
    """
    Возвращает (чистый_текст, url_для_link_параметра).
    Для digest — url пустой (много разных URL, карточка не нужна).
    """
    text = _clean_literal_placeholders(text)
    text = _fix_toponyms(text)  # исправляем топонимы
    text = _ensure_block_separator(text)

    if post_type == 'news':
        first_url = url or _extract_first_url(text)
        if not _has_bilingual_news_blocks(text):
            return '', first_url
        text = _fix_leading_news_emoji_line(text)
        text = _format_fb_news(text)
        text = _fix_hashtags_fb(text, max_tags=2)
        text = re.sub(r'\n{3,}', '\n\n', text)
        return text.strip(), first_url

    elif post_type == 'event':
        first_url = url or _extract_first_url(text)
        text = _format_fb_event(text)
        text = _fix_hashtags_fb(text, max_tags=2)
        text = re.sub(r'\n{3,}', '\n\n', text)
        return text.strip(), first_url

    elif post_type == 'digest':
        # Дайджест в FB: убираем все ссылки, оставляем текст, без link параметра
        text = MD_LINK_RE.sub(r'\1', text)
        text = re.sub(r'https?://\S+', '', text)
        text = text.replace('**', '').replace('`', '').replace('*', '')
        text = re.sub(r'[ \t]+', ' ', text)
        text = re.sub(r' *\n', '\n', text)
        text = _fix_hashtags_fb(text, max_tags=2)
        text = re.sub(r'\n{3,}', '\n\n', text)
        return text.strip(), ''  # пустой URL для дайджеста

    return text.strip(), url


def _format_fb_news(text: str) -> str:
    text = MD_LINK_RE.sub(r'\1', text)
    for pat in (r'Читать подробнее\.?', r'Mehr erfahren\.?', r'Weiterlesen\.?'):
        text = re.sub(pat, '', text, flags=re.IGNORECASE)
    text = re.sub(r'→\s*https?://\S+', '', text)
    text = re.sub(r'https?://\S+', '', text)
    text = text.replace('**', '').replace('`', '').replace('*', '')
    text = re.sub(r'[ \t]+', ' ', text)
    text = re.sub(r' *\n', '\n', text)
    return text


def _format_fb_event(text: str) -> str:
    # Убираем строки 🎟 целиком
    text = re.sub(r'🎟[^\n]*\n?', '', text)
    text = MD_LINK_RE.sub(r'\1', text)
    text = re.sub(r'→\s*https?://\S+', '', text)
    text = re.sub(r'https?://\S+', '', text)
    text = text.replace('**', '').replace('`', '').replace('*', '')
    text = re.sub(r'[ \t]+', ' ', text)
    text = re.sub(r' *\n', '\n', text)
    text = re.sub(r'\n{3,}', '\n\n', text)
    text = text.strip()

    # Добавляем фразу про ссылку под постом в конец каждого блока
    blocks = text.split('\n\n')
    ru_done = False
    de_done = False
    result_blocks = []

    for block in blocks:
        stripped = block.strip()
        if not stripped or stripped.startswith('#'):
            result_blocks.append(block)
            continue

        has_cyrillic = bool(re.search(r'[а-яёА-ЯЁ]{3,}', stripped))
        has_latin = bool(re.search(r'[a-zA-ZäöüÄÖÜß]{3,}', stripped))

        if has_cyrillic and not ru_done:
            if 'ссылке под постом' not in stripped:
                block = block.rstrip() + '\n' + FB_EVENT_LINK_RU
            ru_done = True
        elif has_latin and not has_cyrillic and not de_done:
            if 'über den Link unten' not in stripped:
                block = block.rstrip() + '\n' + FB_EVENT_LINK_DE
            de_done = True

        result_blocks.append(block)

    return '\n\n'.join(result_blocks)
