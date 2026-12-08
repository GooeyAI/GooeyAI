import socket

import pytest

from daras_ai_v2 import settings
from daras_ai_v2.doc_search_settings_widgets import is_user_uploaded_url
from daras_ai_v2.exceptions import UserError
from daras_ai_v2.user_url_requests import get_user_url, raise_for_non_public_url

BUCKET = "test-bucket"
UPLOAD = f"https://storage.googleapis.com/{BUCKET}/daras_ai/media/abc/file.pdf"


@pytest.fixture
def gcs_settings(monkeypatch):
    monkeypatch.setattr(settings, "GS_BUCKET_NAME", BUCKET)
    monkeypatch.setattr(settings, "GS_MEDIA_PATH", "daras_ai/media")


@pytest.fixture
def local_settings(monkeypatch):
    monkeypatch.setattr(settings, "GS_BUCKET_NAME", "")
    monkeypatch.setattr(settings, "APP_BASE_URL", "http://localhost:3000")


@pytest.fixture
def resolves_to(monkeypatch):
    def set_ip(ip: str):
        def getaddrinfo(host, port, *args, **kwargs):
            return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, 0))]

        monkeypatch.setattr(socket, "getaddrinfo", getaddrinfo)

    return set_ip


def test_uploaded_file_is_recognised(gcs_settings):
    assert is_user_uploaded_url(UPLOAD)
    assert is_user_uploaded_url(UPLOAD + "#page=2")


@pytest.mark.parametrize(
    "url",
    [
        f"http://example.com/?p=storage.googleapis.com/{BUCKET}/daras_ai/media",
        f"http://example.com/storage.googleapis.com/{BUCKET}/daras_ai/media/a.pdf",
        f"https://example.com/#storage.googleapis.com/{BUCKET}/daras_ai/media/a.pdf",
        f"https://storage.googleapis.com@example.com/{BUCKET}/daras_ai/media/a.pdf",
        "https://storage.googleapis.com/other-bucket/daras_ai/media/a.pdf",
        f"https://storage.googleapis.com/{BUCKET}/daras_ai/media/../../secret",
        f"https://storage.googleapis.com/{BUCKET}/daras_ai/media/..%2F..%2Fsecret",
        f"https://storage.googleapis.com/{BUCKET}/daras_ai/media",
        "https://example.com:notaport/",
        "",
    ],
)
def test_lookalike_urls_are_not_uploads(gcs_settings, url):
    assert not is_user_uploaded_url(url)


def test_local_uploads(local_settings):
    assert is_user_uploaded_url("http://localhost:3000/media/abc/file.pdf")
    assert not is_user_uploaded_url("http://example.com/media/abc/file.pdf")
    assert not is_user_uploaded_url("http://example.com/?p=/media/abc/file.pdf")
    assert not is_user_uploaded_url("http://localhost:3000/media/../secret")


@pytest.mark.parametrize(
    "ip",
    [
        "10.0.0.5",
        "127.0.0.1",
        "169.254.169.254",
        "172.17.0.1",
        "192.168.1.1",
        "100.64.0.1",
        "0.0.0.0",
        "::1",
        "fd00::1",
        "::ffff:10.0.0.5",
    ],
)
def test_non_public_addresses_are_refused(gcs_settings, resolves_to, ip):
    resolves_to(ip)
    with pytest.raises(UserError):
        raise_for_non_public_url("http://internal-service:3000/status")


def test_public_address_is_allowed(gcs_settings, resolves_to):
    resolves_to("93.184.216.34")
    raise_for_non_public_url("https://example.com/file.pdf")


def test_uploads_skip_the_address_check(local_settings, resolves_to):
    resolves_to("127.0.0.1")
    raise_for_non_public_url("http://localhost:3000/media/abc/file.pdf")


def test_request_is_refused_before_it_is_sent(gcs_settings, resolves_to, monkeypatch):
    resolves_to("10.0.0.5")
    sent = []
    monkeypatch.setattr(
        "requests.adapters.HTTPAdapter.send", lambda *a, **kw: sent.append(a)
    )
    with pytest.raises(UserError):
        get_user_url(
            f"http://internal-service:3000/?p=storage.googleapis.com/{BUCKET}/daras_ai/media"
        )
    assert not sent


def test_redirect_to_a_non_public_address_is_refused(gcs_settings, monkeypatch):
    import requests

    def getaddrinfo(host, port, *args, **kwargs):
        ip = "93.184.216.34" if host == "example.com" else "10.0.0.5"
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, 0))]

    monkeypatch.setattr(socket, "getaddrinfo", getaddrinfo)

    def send(self, request, **kwargs):
        resp = requests.Response()
        resp.status_code = 302
        resp.headers["location"] = "http://internal-service:3000/status"
        resp.url = request.url
        resp.request = request
        resp.raw = None
        return resp

    monkeypatch.setattr("requests.adapters.HTTPAdapter.send", send)
    with pytest.raises(UserError):
        get_user_url("https://example.com/file.pdf")
