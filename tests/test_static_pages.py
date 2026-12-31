from fnmatch import fnmatchcase

import pytest
import requests
from starlette.testclient import TestClient

from daras_ai_v2 import settings
from routers import static_pages
from routers.static_pages import GTAG_PLACEHOLDER, inject_dynamic_html
from server import app

client = TestClient(app)

TITLE = "<title>Kinyarwanda</title></head>"
PAGE = f"<head>{GTAG_PLACEHOLDER}{TITLE}"
GA_TAG = "<!-- Google tag (gtag.js) -->*gtag/js?id=G-TEST*</script>"
GTM_TAG = '<!-- Google Tag Manager -->*gtm.js?id=*"GTM-TEST"*<!-- End Google Tag Manager (noscript) -->'
SITEMAP = b'<?xml version="1.0" encoding="UTF-8"?><urlset></urlset>'


@pytest.mark.parametrize(
    "ga_id, gtm_id, html, expected",
    [
        ("G-TEST", "", PAGE, f"<head>{GA_TAG}{TITLE}"),
        ("", "GTM-TEST", PAGE, f"<head>{GTM_TAG}{TITLE}"),
        ("G-TEST", "GTM-TEST", PAGE, f"<head>{GA_TAG}*{GTM_TAG}{TITLE}"),
        ("", "", PAGE, f"<head>{TITLE}"),
        ("G-TEST", "GTM-TEST", f"<head>{TITLE}", f"<head>{TITLE}"),
    ],
    ids=["ga_id_set", "gtm_id_set", "both_ids_set", "no_ids", "no_placeholder"],
)
def test_inject_dynamic_html_gtag(monkeypatch, ga_id, gtm_id, html, expected):
    monkeypatch.setattr(settings, "GOOGLE_ANALYTICS_ID", ga_id)
    monkeypatch.setattr(settings, "GOOGLE_TAG_MANAGER_ID", gtm_id)

    out = inject_dynamic_html(None, html)

    assert fnmatchcase(out, expected)
    for loader in ("gtag/js?id=", "gtm.js?id="):
        assert out.count(loader) == expected.count(loader)


def test_static_page_keeps_astro_urls(monkeypatch):
    monkeypatch.setattr(settings, "GOOGLE_ANALYTICS_ID", "")
    monkeypatch.setattr(settings, "GOOGLE_TAG_MANAGER_ID", "")
    html = f'<head><base href="/research/">{GTAG_PLACEHOLDER}</head><a href="papers/foo/">Paper</a>'
    assert inject_dynamic_html(None, html) == html.replace(GTAG_PLACEHOLDER, "")


def test_robots_txt(monkeypatch):
    monkeypatch.setattr(settings, "APP_BASE_URL", "https://gooey.ai")

    r = client.get("/robots.txt", follow_redirects=False)

    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/plain")
    assert "Sitemap: https://gooey.ai/sitemap.xml\n" in r.text
    assert "Sitemap: https://gooey.ai/pages-sitemap.xml\n" in r.text


def test_pages_sitemap_passes_through(transactional_db, monkeypatch):
    _mock_cdn(monkeypatch, 200)

    r = client.get("/pages-sitemap.xml", follow_redirects=False)

    assert r.status_code == 200
    assert r.headers["content-type"] == "application/xml"
    assert r.content == SITEMAP


@pytest.mark.parametrize("cdn", [404, requests.Timeout()], ids=["cdn_404", "timeout"])
def test_pages_sitemap_unavailable(transactional_db, monkeypatch, cdn):
    _mock_cdn(monkeypatch, cdn)

    r = client.get("/pages-sitemap.xml", follow_redirects=False)

    assert r.status_code == 503


def _mock_cdn(monkeypatch, cdn: int | Exception):
    # cdn is the status code the cdn answers with, or the exception it raises
    def get(url, **kwargs):
        assert url == "https://pages.example/pages-sitemap.xml"
        if isinstance(cdn, Exception):
            raise cdn
        r = requests.Response()
        r.status_code = cdn
        r._content = SITEMAP
        r.headers["Content-Type"] = "application/xml"
        return r

    monkeypatch.setattr(settings, "CLOUDFLARE_PAGES_URL", "https://pages.example")
    monkeypatch.setattr(static_pages.requests, "get", get)
