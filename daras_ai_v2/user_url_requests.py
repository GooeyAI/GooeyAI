import ipaddress
import socket

import requests
from furl import furl
from requests.adapters import HTTPAdapter
from urllib3.connection import HTTPConnection, HTTPSConnection
from urllib3.connectionpool import HTTPConnectionPool, HTTPSConnectionPool
from urllib3.exceptions import (
    ConnectTimeoutError,
    NameResolutionError,
    NewConnectionError,
)
from urllib3.util.connection import create_connection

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
    def init_poolmanager(self, *args, **kwargs):
        super().init_poolmanager(*args, **kwargs)
        # direct connections go to the address that was checked. A request sent
        # through a proxy is resolved by the proxy, on its own network.
        self.poolmanager.pool_classes_by_scheme = {
            "http": PublicHTTPConnectionPool,
            "https": PublicHTTPSConnectionPool,
        }

    def send(self, request, **kwargs):
        from daras_ai_v2.doc_search_settings_widgets import is_user_uploaded_url

        # our own storage, which is the app itself when files are stored locally
        if is_user_uploaded_url(request.url):
            return HTTPAdapter().send(request, **kwargs)
        raise_for_non_public_url(request.url)
        return super().send(request, **kwargs)


def raise_for_non_public_url(url: str):
    try:
        host = furl(url).host
    except ValueError:
        host = None
    if not host:
        raise UserError(f"{url} is not a valid URL.")
    try:
        resolve_public_ips(host, None)
    except socket.gaierror:
        # let the request fail with its own error
        return


class PublicConnectionMixin:
    """
    Resolves the host itself and connects to the exact address it checked, so the
    host can't resolve to something else between the check and the connection.
    The host name is still used for the Host header and the TLS certificate.
    """

    def _new_conn(self) -> socket.socket:
        try:
            ips = resolve_public_ips(self.host, self.port)
        except socket.gaierror as e:
            raise NameResolutionError(self.host, self, e) from e

        error: Exception | None = None
        for ip in ips:
            try:
                return create_connection(
                    (ip, self.port),
                    self.timeout,
                    source_address=self.source_address,
                    socket_options=self.socket_options,
                )
            except socket.timeout:
                error = ConnectTimeoutError(
                    self,
                    f"Connection to {self.host} timed out. "
                    f"(connect timeout={self.timeout})",
                )
            except OSError as e:
                error = NewConnectionError(
                    self, f"Failed to establish a new connection: {e}"
                )
        raise error


class PublicHTTPConnection(PublicConnectionMixin, HTTPConnection):
    pass


class PublicHTTPSConnection(PublicConnectionMixin, HTTPSConnection):
    pass


class PublicHTTPConnectionPool(HTTPConnectionPool):
    ConnectionCls = PublicHTTPConnection


class PublicHTTPSConnectionPool(HTTPSConnectionPool):
    ConnectionCls = PublicHTTPSConnection


def resolve_public_ips(host: str, port: int | None) -> list[str]:
    """Every address the host resolves to, refusing the host if any isn't public."""
    try:
        addrinfo = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except UnicodeError as e:
        raise UserError(f"{host} is not a valid host name.") from e
    ips = []
    for *_, sockaddr in addrinfo:
        ip = sockaddr[0]
        if not is_public_ip(ipaddress.ip_address(ip.split("%")[0])):
            raise UserError(
                f"{host} is not a public address, so we can't fetch files from it."
            )
        if ip not in ips:
            ips.append(ip)
    return ips


def is_public_ip(ip: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped:
        ip = ip.ipv4_mapped
    return ip.is_global and not ip.is_multicast
