RSS_SOURCES = [
    {
        'name': 'NDR Hamburg',
        'url': 'https://www.ndr.de/nachrichten/hamburg/index-rss.xml',
        'hamburg_only': True,
    },
    {
        'name': 'MOPO',
        'url': 'https://www.mopo.de/feed/',
        'hamburg_only': True,
        # Пересечение с Abendblatt на крупных ЧП/криминале — ловит title_hash дедупликация.
        # MOPO даёт уникальный контент: HSV/St.Pauli, городская жизнь, скандалы.
    },
]

EVENT_RSS_SOURCES = [
    {
        'name': 'Kultur Hamburg - Veranstaltungen',
        'url': 'https://www.kultur-hamburg.de/rss/veranstaltung/',
        'type': 'event',
    },
    {
        'name': 'Kultur Hamburg - Kurse & Workshops',
        'url': 'https://www.kultur-hamburg.de/rss/kurs/',
        'type': 'course',
    },
]

STOP_TITLES = {
    # Abendblatt: ежедневные рубрики
    'noch nichts vor? das geht heute in hamburg',
    'noch nichts vor? das geht morgen in hamburg',
    'was ist heute in hamburg los',
    'was geht heute in hamburg',
    'heute in hamburg',
    # Abendblatt: еженедельные дайджесты мероприятий
    # LLM получает список концертов/кино и галлюцинирует "горячую новость"
    'was sie in dieser woche in hamburg alles erleben können',
    'was sie diese woche in hamburg erleben können',
    'comedy, kino, kunst: was sie in dieser woche in hamburg erleben können',
    'was ist diese woche in hamburg los',
    'das ist diese woche in hamburg los',
    'tipps für hamburg: das ist diese woche los',
    'tipps für hamburg: das ist heute los',
}

HAMBURG_KEYWORDS = [
    'hamburg', 'hamburgisch', 'hansestadt', 'hanseatisch',
    'alster', 'elbe', 'hafen', 'reeperbahn', 'altona',
    'wandsbek', 'bergedorf', 'harburg', 'eimsbüttel',
    'hvv', 'hochbahn', 'bürgerschaft', 'hamburger senat',
    'elbphilharmonie', 'hsv', 'st. pauli', 'norddeutsch',
    'schleswig-holstein',
]

LARGE_EVENT_KEYWORDS = [
    'festival', 'marathon', 'messe', 'triathlon',
    'elbphilharmonie', 'barclays', 'volkspark', 'stadtpark',
    'dom ', 'hafengeburtstag', 'reeperbahn festival',
    'hurricane', 'ironman', 'konzert',
]

BANNED_HASHTAGS = {
    # Наркотики
    'drogen', 'kokain', 'heroin', 'drogenhandel',
    'наркотики', 'кокаин', 'героин',
    # Насилие
    'mord', 'totschlag', 'vergewaltigung', 'terror', 'terrorist',
    'waffen', 'schiessen', 'bombe',
    'убийство', 'теракт', 'оружие',
    # Транслитерации от Groq/llama
    'gamburg', 'gamburge', 'gamburga',
    'piter', 'moskva', 'moskau',
}

TOPONYM_MAP = {
    'hamburg': 'Гамбург',
    'lüneburg': 'Люнебург',
    'kiel': 'Киль',
    'lübeck': 'Любек',
    'flensburg': 'Фленсбург',
    'rostock': 'Росток',
    'schwerin': 'Шверин',
    'hannover': 'Ганновер',
    'bremen': 'Бремен',
    'altona': 'Альтона',
    'bergedorf': 'Бергедорф',
    'harburg': 'Харбург',
    'wandsbek': 'Вандсбек',
    'eimsbüttel': 'Эймсбюттель',
}

POLL_INTERVAL_NEWS = 300
POLL_INTERVAL_EVENTS = 3600
MAX_POSTS_PER_CYCLE = 5
PAUSE_BETWEEN_POSTS = 120
