from fnmatch import fnmatchcase

import pytest

from daras_ai_v2 import settings
from routers.static_pages import BASE_HREF_PLACEHOLDER, inject_dynamic_html

BASE_HREF = "https://gooey-static-pages.pages.dev/language/kinyarwanda/"
BASE_TAG = f'<base href="{BASE_HREF}" />'
TITLE = "<title>Kinyarwanda</title></head>"


@pytest.mark.parametrize(
    "ga_id, html, expected",
    [
        (
            "G-TEST",
            f"<head>{BASE_HREF_PLACEHOLDER}{TITLE}",
            f"<head>{BASE_TAG}<!-- Google tag (gtag.js) -->*gtag/js?id=G-TEST*</script>{TITLE}",
        ),
        ("", f"<head>{BASE_HREF_PLACEHOLDER}{TITLE}", f"<head>{BASE_TAG}{TITLE}"),
        ("G-TEST", f"<head>{TITLE}", f"<head>{TITLE}"),
    ],
    ids=["ga_id_set", "no_ids", "no_placeholder"],
)
def test_inject_dynamic_html_gtag(monkeypatch, ga_id, html, expected):
    monkeypatch.setattr(settings, "GOOGLE_ANALYTICS_ID", ga_id)
    monkeypatch.setattr(settings, "GOOGLE_TAG_MANAGER_ID", "")

    out = inject_dynamic_html(None, html, BASE_HREF)

    assert fnmatchcase(out, expected)
    assert out.count("gtag/js") == expected.count("gtag/js")
