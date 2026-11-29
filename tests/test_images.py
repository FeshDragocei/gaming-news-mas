"""Тесты resolver'а картинок без реальной сети."""
from __future__ import annotations

import httpx

from core.images import ImageResolver


def make_client(handler) -> httpx.Client:
    return httpx.Client(transport=httpx.MockTransport(handler))


def test_og_image_preferred_over_rss():
    html = """
    <html><head>
      <meta property="og:image" content="https://cdn.example.com/og.jpg">
    </head></html>
    """

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text=html)

    resolver = ImageResolver(client=make_client(handler))
    result = resolver.resolve(
        "https://example.com/article",
        "Some news",
        rss_image_url="https://cdn.example.com/rss.jpg",
    )
    assert result is not None
    assert result.url == "https://cdn.example.com/og.jpg"
    assert result.source == "og"


def test_rss_fallback_when_no_og_image():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text="<html></html>")

    resolver = ImageResolver(client=make_client(handler))
    result = resolver.resolve(
        "https://example.com/article",
        "Some news",
        rss_image_url="https://cdn.example.com/rss.jpg",
    )
    assert result is not None
    assert result.url == "https://cdn.example.com/rss.jpg"
    assert result.source == "rss"


def test_gnm_rss_image_is_upgraded_to_1200():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text="<html></html>")

    resolver = ImageResolver(client=make_client(handler))
    result = resolver.resolve(
        "https://example.com/article",
        "Some news",
        rss_image_url=(
            "https://assetsio.gnwcdn.com/image.png"
            "?width=690&quality=85&format=jpg"
        ),
    )
    assert result is not None
    assert "width=1200" in result.url


def test_og_image_absolute_and_relative():
    html = """
    <html><head>
      <meta property="og:image" content="/img/cover.jpg">
    </head></html>
    """

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text=html)

    resolver = ImageResolver(client=make_client(handler))
    result = resolver.resolve("https://example.com/article", "Some news")
    assert result is not None
    assert result.url == "https://example.com/img/cover.jpg"
    assert result.source == "og"


def test_steam_fallback_when_no_og_image():
    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/article":
            return httpx.Response(200, text="<html></html>")
        if "storesearch" in path:
            return httpx.Response(
                200,
                json={"items": [{"id": 123, "name": "Test Game"}]},
            )
        if "appdetails" in path:
            return httpx.Response(
                200,
                json={"123": {"data": {"header_image": "https://cdn/header.jpg"}}},
            )
        return httpx.Response(404)

    resolver = ImageResolver(client=make_client(handler))
    result = resolver.resolve("https://example.com/article", "Test Game")
    assert result is not None
    assert result.url == "https://cdn/header.jpg"
    assert result.source == "steam"


def test_wikipedia_fallback_when_steam_empty():
    def handler(request: httpx.Request) -> httpx.Response:
        if "wikipedia" in str(request.url):
            return httpx.Response(
                200,
                json={
                    "query": {
                        "pages": {
                            "1": {"thumbnail": {"source": "https://wiki/cover.jpg"}}
                        }
                    }
                },
            )
        return httpx.Response(404)

    resolver = ImageResolver(client=make_client(handler))
    result = resolver.resolve("https://example.com/article", "Obscure Game")
    assert result is not None
    assert result.url == "https://wiki/cover.jpg"
    assert result.source == "wikipedia"


def test_no_image_returns_none():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(404)

    resolver = ImageResolver(client=make_client(handler))
    assert resolver.resolve("https://example.com/article", "Nothing") is None


def test_best_steam_match_prefers_exact_name():
    items = [
        {"id": 1, "name": "Cyberpunk 2077"},
        {"id": 2, "name": "Cyberpunk 2077: Phantom Liberty"},
    ]
    assert ImageResolver._best_steam_match("Cyberpunk 2077", items) == 1
