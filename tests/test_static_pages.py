from fnmatch import fnmatchcase

import pytest

from daras_ai_v2 import settings
from routers.static_pages import BASE_HREF_PLACEHOLDER, inject_dynamic_html

BASE_HREF = "https://gooey-static-pages.pages.dev/language/kinyarwanda/"
BASE_TAG = f'<base href="{BASE_HREF}" />'
TITLE = "<title>Kinyarwanda</title></head>"
PAGE = f"<head>{BASE_HREF_PLACEHOLDER}{TITLE}"
GA_TAG = "<!-- Google tag (gtag.js) -->*gtag/js?id=G-TEST*</script>"
GTM_TAG = '<!-- Google Tag Manager -->*gtm.js?id=*"GTM-TEST"*<!-- End Google Tag Manager (noscript) -->'


@pytest.mark.parametrize(
    "ga_id, gtm_id, html, expected",
    [
        ("G-TEST", "", PAGE, f"<head>{BASE_TAG}{GA_TAG}{TITLE}"),
        ("", "GTM-TEST", PAGE, f"<head>{BASE_TAG}{GTM_TAG}{TITLE}"),
        ("G-TEST", "GTM-TEST", PAGE, f"<head>{BASE_TAG}{GA_TAG}*{GTM_TAG}{TITLE}"),
        ("", "", PAGE, f"<head>{BASE_TAG}{TITLE}"),
        ("G-TEST", "GTM-TEST", f"<head>{TITLE}", f"<head>{TITLE}"),
    ],
    ids=["ga_id_set", "gtm_id_set", "both_ids_set", "no_ids", "no_placeholder"],
)
def test_inject_dynamic_html_gtag(monkeypatch, ga_id, gtm_id, html, expected):
    monkeypatch.setattr(settings, "GOOGLE_ANALYTICS_ID", ga_id)
    monkeypatch.setattr(settings, "GOOGLE_TAG_MANAGER_ID", gtm_id)

    out = inject_dynamic_html(None, html, BASE_HREF)

    assert fnmatchcase(out, expected)
    for loader in ("gtag/js?id=", "gtm.js?id="):
        assert out.count(loader) == expected.count(loader)
