"""
Use this instead of `requests` to download a user-provided url.

    from daras_ai_v2 import safe_requests

    r = safe_requests.get(url)
    r = safe_requests.head(url, use_scraping_proxy=True, timeout=10)

The url is fetched by the egress proxy worker (see egress_proxy_cf/), so the request
leaves from Cloudflare's network and can't reach our private network (SSRF).

These are fetched directly instead:
- files uploaded to our own GCS bucket
- everything, when use_scraping_proxy=True and the scraping proxy is configured -
  it fetches from its own network
- everything else, when settings.EGRESS_PROXY_URL is not set (e.g. a local install,
  where the worker couldn't reach local urls anyway)
"""

import requests

from daras_ai.image_input import is_gcs_public_media_url
from daras_ai_v2 import settings
from daras_ai_v2.scraping_proxy import SCRAPING_PROXIES, requests_scraping_kwargs

# keep in sync with egress_proxy_cf/src/server.ts
PROXY_HEADER = "X-Gooey-Egress-Proxy"
ERROR_HEADER = "X-Gooey-Egress-Error"
FINAL_URL_HEADER = "X-Gooey-Final-Url"
CONTENT_LENGTH_HEADER = "X-Gooey-Content-Length"

# what a plain requests.get() sends, so the target sees the same request
DEFAULT_HEADERS = {"User-Agent": requests.utils.default_user_agent(), "Accept": "*/*"}


class EgressProxyError(requests.exceptions.ConnectionError):
    """The egress proxy could not fetch the url."""


def get(url: str, **kwargs) -> requests.Response:
    return request("GET", url, **kwargs)


def head(url: str, **kwargs) -> requests.Response:
    return request("HEAD", url, **kwargs)


def request(
    method: str,
    url: str,
    *,
    headers: dict[str, str] | None = None,
    timeout: float | None = None,
    stream: bool = False,
    use_scraping_proxy: bool = False,
) -> requests.Response:
    """
    Only takes the arguments that mean the same thing when the worker makes the
    request. Anything else would apply to our request to the worker, not the target.
    """
    kwargs = dict(timeout=timeout, stream=stream)
    if is_gcs_public_media_url(url):
        return requests.request(method, url, headers=headers, **kwargs)
    if use_scraping_proxy:
        scraping_kwargs = requests_scraping_kwargs()
        # a fake user agent, unless the caller set their own
        headers = scraping_kwargs["headers"] | (headers or {})
        if SCRAPING_PROXIES:
            kwargs = scraping_kwargs | kwargs | dict(headers=headers)
            return requests.request(method, url, **kwargs)
        # no scraping proxy: carry on below, with the fake user agent
    if not settings.EGRESS_PROXY_URL:
        return requests.request(method, url, headers=headers, **kwargs)

    # the request for the worker to make. only this reaches the target
    target_request = dict(
        method=method,
        url=url,
        headers=DEFAULT_HEADERS | (headers or {}),
    )
    response = requests.request(
        "POST",
        settings.EGRESS_PROXY_URL,
        json=target_request,
        headers={
            "CF-Access-Client-Id": settings.CF_ACCESS_CLIENT_ID,
            "CF-Access-Client-Secret": settings.CF_ACCESS_CLIENT_SECRET,
        },
        **kwargs,
    )
    if PROXY_HEADER not in response.headers:
        response.close()
        raise EgressProxyError(
            f"Unexpected response from the egress proxy ({response.status_code}). "
            "Check EGRESS_PROXY_URL and the Cloudflare Access service token."
        )
    error = response.headers.get(ERROR_HEADER)
    if error:
        response.close()
        raise EgressProxyError(f"{url}: {error}")
    # error messages show the response's url to the user
    response.url = response.headers.get(FINAL_URL_HEADER) or url
    # the worker's own Content-Length is 0 for a HEAD, whatever the file's size
    content_length = response.headers.get(CONTENT_LENGTH_HEADER)
    if content_length:
        response.headers["Content-Length"] = content_length
    return response
