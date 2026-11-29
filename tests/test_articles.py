"""Тесты извлечения текста статьи."""
import httpx

from core.articles import fetch_article_text


def test_extracts_long_paragraphs():
    long_text = "Это длинный абзац статьи. " * 10
    html = (
        "<html><body><article>"
        "<p>Коротко</p>"
        f"<p>{long_text}</p>"
        "</article></body></html>"
    )

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text=html)

    client = httpx.Client(transport=httpx.MockTransport(handler))
    text = fetch_article_text("https://example.com", client=client)

    assert "длинный абзац" in text
    assert "Коротко" not in text
