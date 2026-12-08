import ipaddress
import socket

import requests
from furl import furl
from requests.adapters import HTTPAdapter

from daras_ai_v2.exceptions import UserError


def get_user_url(url: str, **kwargs) -> requests.Response:
    """`requests.get()` for a url that a user gave us."""
    return request_user_url("GET", url, **kwargs)


def request_user_url(method: str, url: str, **kwargs) -> requests.Response:
    """
    `requests.request()` for a url that a user gave us.

    Refuses a url that doesn't resolve to a public address, and checks again on
    every redirect, so a public url can't be used to send us somewhere else.
    """
    session = requests.Session()
    adapter = PublicOnlyAdapter()
    session.mount("http://", adapter)
    session.mount("https://", adapter)
    return session.request(method, url, **kwargs)


class PublicOnlyAdapter(HTTPAdapter):
    def send(self, request, **kwargs):
        raise_for_non_public_url(request.url)
        return super().send(request, **kwargs)


def raise_for_non_public_url(url: str):
    from daras_ai_v2.doc_search_settings_widgets import is_user_uploaded_url

    # our own storage, which is the app itself when files are stored locally
    if is_user_uploaded_url(url):
        return
    try:
        host = furl(url).host
    except ValueError:
        host = None
    if not host:
        raise UserError(f"{url} is not a valid URL.")
    try:
        addrinfo = socket.getaddrinfo(host, None)
    except (socket.gaierror, UnicodeError):
        # let the request fail with its own error
        return
    for *_, sockaddr in addrinfo:
        ip = ipaddress.ip_address(sockaddr[0].split("%")[0])
        if not is_public_ip(ip):
            raise UserError(
                f"{host} is not a public address, so we can't fetch files from it."
            )


def is_public_ip(ip: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped:
        ip = ip.ipv4_mapped
    return ip.is_global and not ip.is_multicast
