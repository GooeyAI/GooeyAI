from unittest.mock import Mock, patch

import pytest
import requests

from daras_ai_v2 import safe_requests, settings
from daras_ai_v2.fake_user_agents import FAKE_USER_AGENTS

PROXY_URL = "https://egress.example.workers.dev/"
# what a request that skips the proxy is sent with, when the caller passes nothing
DIRECT_KWARGS = dict(headers=None, timeout=None, stream=False)


@pytest.fixture
def sent(monkeypatch):
    """Records every request that leaves, and answers it with `sent.response`."""
    monkeypatch.setattr(settings, "EGRESS_PROXY_URL", PROXY_URL)
    monkeypatch.setattr(settings, "CF_ACCESS_CLIENT_ID", "test-id")
    monkeypatch.setattr(settings, "CF_ACCESS_CLIENT_SECRET", "test-secret")
    monkeypatch.setattr(settings, "GCS_PUBLIC_BUCKET_NAME", "test-bucket")
    monkeypatch.setattr(settings, "GCS_PUBLIC_MEDIA_PATH", "daras_ai/media")
    monkeypatch.setattr(safe_requests, "SCRAPING_PROXIES", {})

    class Sent(list):
        response = make_response(200, {safe_requests.PROXY_HEADER: "1"})

    sent = Sent()

    def fake_request(method, url, **kwargs):
        sent.append((method, url, kwargs))
        return sent.response

    with patch.object(safe_requests.requests, "request", fake_request):
        yield sent


def make_response(status: int, headers: dict) -> requests.Response:
    response = requests.Response()
    response.status_code = status
    response.headers.update(headers)
    response.url = PROXY_URL
    response.raw = Mock()
    return response


def test_user_url_goes_through_the_proxy(sent):
    r = safe_requests.get("https://example.com/a.png?b=c", timeout=5)

    [(method, url, kwargs)] = sent
    assert (method, url) == ("POST", PROXY_URL)
    assert kwargs == dict(
        timeout=5,
        stream=False,
        # what the worker should send to the target
        json=dict(
            method="GET",
            url="https://example.com/a.png?b=c",
            headers=safe_requests.DEFAULT_HEADERS,
        ),
        # what gets us past Cloudflare Access, and goes no further
        headers={
            "CF-Access-Client-Id": "test-id",
            "CF-Access-Client-Secret": "test-secret",
        },
    )
    assert r.url == "https://example.com/a.png?b=c"


def test_callers_headers_are_for_the_target(sent):
    safe_requests.get("https://example.com/", headers={"User-Agent": "me", "X-A": "b"})

    [(_, _, kwargs)] = sent
    assert kwargs["json"]["headers"] == {
        "User-Agent": "me",
        "Accept": "*/*",
        "X-A": "b",
    }
    assert set(kwargs["headers"]) == {"CF-Access-Client-Id", "CF-Access-Client-Secret"}


@pytest.mark.parametrize(
    "kwargs",
    [dict(params={"a": "1"}), dict(allow_redirects=False), dict(auth=("u", "p"))],
)
def test_arguments_the_worker_cannot_honour_are_refused(sent, kwargs):
    with pytest.raises(TypeError, match="unexpected keyword argument"):
        safe_requests.get("https://example.com/", **kwargs)
    assert not sent


def test_head_response_describes_the_target(sent):
    sent.response = make_response(
        200,
        {
            safe_requests.PROXY_HEADER: "1",
            safe_requests.FINAL_URL_HEADER: "https://cdn.example.com/a.png",
            safe_requests.CONTENT_LENGTH_HEADER: "13264",
            "Content-Length": "0",
        },
    )

    r = safe_requests.head("https://example.com/a.png")

    assert sent[0][2]["json"]["method"] == "HEAD"
    # the final url after redirects, and the file's size rather than the reply's
    assert r.url == "https://cdn.example.com/a.png"
    assert r.headers["Content-Length"] == "13264"


def test_own_bucket_is_fetched_directly(sent):
    safe_requests.get(
        "https://storage.googleapis.com/test-bucket/daras_ai/media/a/b.png"
    )

    url = "https://storage.googleapis.com/test-bucket/daras_ai/media/a/b.png"
    assert sent == [("GET", url, DIRECT_KWARGS)]


@pytest.mark.parametrize(
    "url",
    [
        "https://storage.googleapis.com/other-bucket/daras_ai/media/a.png",
        "http://10.0.0.5/?x=storage.googleapis.com/test-bucket/daras_ai/media/a.png",
    ],
)
def test_urls_that_only_look_like_our_bucket_go_through_the_proxy(sent, url):
    safe_requests.get(url)

    assert sent[0][1] == PROXY_URL


@pytest.mark.parametrize("egress_proxy_url", [PROXY_URL, ""])
def test_scraping_proxy_is_used_directly(sent, monkeypatch, egress_proxy_url):
    monkeypatch.setattr(settings, "EGRESS_PROXY_URL", egress_proxy_url)
    proxies = {"http": "http://u:p@scraper:1", "https": "http://u:p@scraper:1"}
    monkeypatch.setattr(safe_requests, "SCRAPING_PROXIES", proxies)
    scraping_kwargs = dict(headers={"User-Agent": "fake"}, proxies=proxies, verify="ca")
    monkeypatch.setattr(
        safe_requests, "requests_scraping_kwargs", lambda: scraping_kwargs
    )

    safe_requests.get("https://example.com/", use_scraping_proxy=True, timeout=5)

    expected = scraping_kwargs | dict(timeout=5, stream=False)
    assert sent == [("GET", "https://example.com/", expected)]


def test_scraping_falls_back_to_the_egress_proxy(sent):
    safe_requests.get("https://example.com/", use_scraping_proxy=True)

    [(_, url, kwargs)] = sent
    assert url == PROXY_URL
    assert kwargs["json"]["headers"]["User-Agent"] in FAKE_USER_AGENTS
    assert "proxies" not in kwargs and "verify" not in kwargs


def test_without_a_proxy_url_requests_are_direct(sent, monkeypatch):
    monkeypatch.setattr(settings, "EGRESS_PROXY_URL", "")

    safe_requests.get("https://example.com/")

    assert sent == [("GET", "https://example.com/", DIRECT_KWARGS)]


def test_without_any_proxy_scraping_still_fakes_the_user_agent(sent, monkeypatch):
    monkeypatch.setattr(settings, "EGRESS_PROXY_URL", "")

    safe_requests.get("https://example.com/", use_scraping_proxy=True)

    [(method, url, kwargs)] = sent
    assert (method, url) == ("GET", "https://example.com/")
    assert kwargs["headers"]["User-Agent"] in FAKE_USER_AGENTS


def test_proxy_failure_raises_a_requests_error(sent):
    sent.response = make_response(
        502,
        {
            safe_requests.PROXY_HEADER: "1",
            safe_requests.ERROR_HEADER: "TypeError: fetch failed",
        },
    )

    with pytest.raises(requests.RequestException, match="fetch failed"):
        safe_requests.get("https://example.com/")


def test_response_that_is_not_from_the_proxy_raises(sent):
    # e.g. a Cloudflare Access login page
    sent.response = make_response(403, {})

    with pytest.raises(safe_requests.EgressProxyError):
        safe_requests.get("https://example.com/")
