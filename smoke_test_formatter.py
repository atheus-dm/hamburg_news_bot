import re
import sys

from publishers.formatter import for_facebook, for_telegram


def _assert(condition: bool, message: str) -> None:
    if not condition:
        raise AssertionError(message)


def test_no_text_after_ru_link() -> None:
    url = "https://example.com/news-1"
    sample = (
        "🎭 RU первая фраза. Читать подробнее (https://example.com/news-1)\n\n"
        "RU вторая фраза после ссылки.\n\n"
        "DE erster Satz. Mehr erfahren (https://example.com/news-1)\n\n"
        "DE zweiter Satz danach.\n\n"
        "#Hamburg #HamburgNews #Гамбург"
    )
    out = for_telegram(sample, url=url, post_type="news")
    parts = [p.strip() for p in re.split(r"\n{2,}", out) if p.strip()]
    _assert(len(parts) >= 3, "Ожидается RU, DE и hashtags блок")
    _assert("Читать подробнее</a>" in parts[0], "RU блок должен содержать ссылку")
    _assert("Mehr erfahren</a>" in parts[1], "DE блок должен содержать ссылку")
    _assert(parts[2].startswith("#"), "Третий блок должен быть с хэштегами")


def test_bracket_artifacts_removed() -> None:
    url = "https://example.com/news-2"
    sample = (
        "🚇\n\n"
        "В Гамбурге тестовый текст. Читать подробнее (https://example.com/news-2)\n\n"
        "(\n\n"
        "In Hamburg Testtext. Mehr erfahren (https://example.com/news-2)\n\n"
        "(\n\n"
        "#Hamburg #HamburgNews #Гамбург"
    )
    out = for_telegram(sample, url=url, post_type="news")
    _assert("\n(\n" not in out, "Одиночные скобки должны быть удалены")
    _assert(not re.search(r"^\s*[\(\)\[\]\{\}]+\s*$", out, flags=re.MULTILINE), "Скобочные строки недопустимы")


def test_emoji_and_text_same_line() -> None:
    url = "https://example.com/news-3"
    sample = (
        "🏗\n\n"
        "В Гамбурге тестовый текст. Читать подробнее (https://example.com/news-3)\n\n"
        "In Hamburg Testtext. Mehr erfahren (https://example.com/news-3)\n\n"
        "#Hamburg #HamburgNews #Гамбург"
    )
    out = for_telegram(sample, url=url, post_type="news")
    first_line = out.splitlines()[0]
    _assert(first_line.startswith("🏗 "), "Эмодзи должен быть в одной строке с текстом")


def test_de_only_news_rejected() -> None:
    url = "https://example.com/news-4"
    sample = (
        "🔥 Beim Start in Hatten stürzte ein Kleinflugzeug ab. Mehr erfahren (https://example.com/news-4)\n\n"
        "#Hamburg #HamburgNews #Гамбург #Flugzeugabsturz"
    )
    out = for_telegram(sample, url=url, post_type="news")
    _assert(out == "", "DE-only news должен быть отклонен форматтером")


def test_fb_emoji_and_text_same_line() -> None:
    url = "https://example.com/news-5"
    sample = (
        "🏗\n\n"
        "В Гамбурге тестовый текст для Facebook. Читать подробнее (https://example.com/news-5)\n\n"
        "In Hamburg Testtext fuer Facebook. Mehr erfahren (https://example.com/news-5)\n\n"
        "#Hamburg #HamburgNews #Гамбург"
    )
    out_text, out_link = for_facebook(sample, url=url, post_type="news")
    _assert(out_link == url, "Ссылка для FB должна сохраниться")
    first_line = out_text.splitlines()[0]
    _assert(first_line.startswith("🏗 "), "В FB эмодзи должен быть в одной строке с текстом")


def main() -> int:
    tests = [
        ("no_text_after_ru_link", test_no_text_after_ru_link),
        ("bracket_artifacts_removed", test_bracket_artifacts_removed),
        ("emoji_and_text_same_line", test_emoji_and_text_same_line),
        ("de_only_news_rejected", test_de_only_news_rejected),
        ("fb_emoji_and_text_same_line", test_fb_emoji_and_text_same_line),
    ]
    failed = []

    for name, fn in tests:
        try:
            fn()
            print(f"[OK] {name}")
        except Exception as e:
            print(f"[FAIL] {name}: {e}")
            failed.append(name)

    if failed:
        print(f"\nИтог: {len(failed)} тест(а/ов) не прошли: {', '.join(failed)}")
        return 1

    print("\nИтог: все smoke-тесты прошли")
    return 0


if __name__ == "__main__":
    sys.exit(main())
