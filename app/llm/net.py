"""HTTP for providers: a client that sends credentials only to hosts a provider is allowed to use.

Every request names the hosts it may go to (the provider's allowlist, see providers/catalog.py). A request to any other host,
a plain http:// address (except a server on this PC), or an address with a user name in it is refused before anything is sent.
Redirects are followed by hand, up to 5, and only to hosts of the same allowlist: a redirect anywhere else is refused, so an
Authorization header can never follow a redirect to another host.
"""
from urllib.parse import urljoin, urlsplit

import httpx

from app.llm.errors import LlmError, network_error
from app.version import __version__

USER_AGENT = f"ComfyPlanner/{__version__}"
MAX_REDIRECTS = 5
LOOPBACK = ("127.0.0.1", "localhost", "::1")


def check_url(url: str, hosts: frozenset | set, label: str) -> None:
    """Raise LlmError('config') unless `url` is https (or http on this PC) and its host is in `hosts`."""
    parts = urlsplit(url)
    host = (parts.hostname or "").lower()
    if parts.username or parts.password:
        raise LlmError("config", f"{label}: the address has a user name or password in it; refused.")
    if parts.scheme != "https" and not (parts.scheme == "http" and host in LOOPBACK):
        raise LlmError("config", f"{label}: only https:// addresses are used (refused {parts.scheme or 'no scheme'}://).")
    if host not in {h.lower() for h in hosts}:
        raise LlmError("config", f"{label}: {host or 'that address'} is not an address this provider may use, so no key or login is sent there.")


class GuardedHttp:
    def __init__(self, transport: httpx.AsyncBaseTransport | None = None, timeout: float = 600):
        self._client = httpx.AsyncClient(transport=transport, timeout=timeout, follow_redirects=False, headers={"User-Agent": USER_AGENT})

    async def close(self):
        await self._client.aclose()

    async def send(self, method: str, url: str, *, hosts, label: str, headers: dict | None = None, json=None, data=None,
                   params: dict | None = None, stream: bool = False, timeout: float | None = None) -> httpx.Response:
        """The response (a streamed one must be closed by the caller). Transport failures become LlmError('network'). HTTP error
        statuses are returned, not raised: the caller maps them (see errors.http_error)."""
        kwargs = {"timeout": timeout} if timeout else {}
        for hop in range(MAX_REDIRECTS + 1):
            check_url(url, hosts, label)
            request = self._client.build_request(method, url, headers=headers, json=json, data=data, params=params, **kwargs)
            try:
                response = await self._client.send(request, stream=stream)
            except httpx.HTTPError as e:
                raise network_error(label, e) from None
            location = response.headers.get("location")
            if response.status_code not in (301, 302, 303, 307, 308) or not location:
                return response
            await response.aclose()
            url = urljoin(str(response.url), location)
            if response.status_code == 303 or (response.status_code in (301, 302) and method != "GET"):
                method, json, data = "GET", None, None
            params = None
        raise LlmError("network", f"{label}: too many redirects.")
