"""Shared proxy-aware requests.Session builder.

Used by both fetch_page_text.py (Chromium route-interception) and
fetch_raw.py (plain HTTP fetch) -- both need to reach real sites through
this environment's HTTPS_PROXY when it's set (docs/COLLECTION_PROXY_ISSUE.md),
and fall back to a direct connection when it isn't, e.g. a dev laptop.

The session retries a failed source fetch with the same policy as
src/lib/http.ts's get(): 3 attempts in all, 1s then 2s apart, on a connect or
read error/timeout, a 429 or any 5xx -- never another 4xx. A Retry-After is
honoured up to 30s; past that the request fails at once with RateLimitedError.
fetch_page_text.py's browser relay opts out (retry=False), as its TS
counterpart, which uses lib/http.ts's request() rather than get(), does.
"""

import os
from typing import Any

import requests
from requests.adapters import HTTPAdapter
from requests.utils import should_bypass_proxies
from urllib3.response import BaseHTTPResponse
from urllib3.util.retry import Retry

# A Retry-After past this is a ban, not a blip (cinespeak has sent 429s).
MAX_RETRY_AFTER_S = 30
_RETRY_STATUSES = frozenset([429, *range(500, 600)])


class RateLimitedError(Exception):
    """A source asked for a longer wait than a run will spend.

    Deliberately not a ValueError/OSError, which urllib3 and requests would
    rewrap or retry (as common.SpotifyRateLimitedError).
    """


class _SourceRetry(Retry):
    """urllib3 Retry that refuses to sleep through a ban, as common._CappedRetry."""

    # urllib3's default would also retry a 413 that sends Retry-After.
    RETRY_AFTER_STATUS_CODES = _RETRY_STATUSES

    def get_backoff_time(self) -> float:
        # urllib3 retries the first failure at once; back off 1s, then 2s.
        return float(self.backoff_factor * 2 ** (len(self.history) - 1))

    def sleep_for_retry(self, response: BaseHTTPResponse) -> bool:
        retry_after = self.get_retry_after(response)
        if retry_after is not None and retry_after > MAX_RETRY_AFTER_S:
            raise RateLimitedError(
                f"HTTP {response.status} asked to retry after {response.headers.get('Retry-After')}, "
                f"more than the {MAX_RETRY_AFTER_S}s a run will wait"
            )
        return super().sleep_for_retry(response)


class _ProxySession(requests.Session):
    """A Session whose explicit `proxies` still honor NO_PROXY.

    requests applies NO_PROXY only to proxies it discovers from the
    environment, not to ones set on `session.proxies`, so loopback and other
    NO_PROXY hosts would otherwise be sent through the proxy.
    """

    def merge_environment_settings(
        self,
        url: str,
        proxies: dict[str, str] | None,
        stream: bool | None,
        verify: bool | str | None,
        cert: str | tuple[str, str] | None,
    ) -> dict[str, Any]:
        settings = super().merge_environment_settings(url, proxies, stream, verify, cert)
        if should_bypass_proxies(url, no_proxy=None):
            settings["proxies"] = {}
        return settings


def build_session(retry: bool = True) -> requests.Session:
    session = _ProxySession()
    if retry:
        adapter = HTTPAdapter(
            max_retries=_SourceRetry(
                total=2,
                backoff_factor=1,
                status_forcelist=_RETRY_STATUSES,
                allowed_methods=frozenset(["GET"]),
                # A final 429/5xx comes back as the response, so raise_for_status()
                # reports it as before rather than as a RetryError.
                raise_on_status=False,
            )
        )
        session.mount("http://", adapter)
        session.mount("https://", adapter)
    proxy_url = (
        os.environ.get("HTTPS_PROXY")
        or os.environ.get("https_proxy")
        or os.environ.get("HTTP_PROXY")
        or os.environ.get("http_proxy")
    )
    if proxy_url:
        session.proxies = {"http": proxy_url, "https": proxy_url}
    return session
