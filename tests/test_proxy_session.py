"""Tests for scripts/proxy_session.py: explicit proxies must still honor
NO_PROXY, and source fetches retry within their caps."""

import sys
import threading
import time
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace

import pytest
import requests

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import proxy_session as ps


@pytest.fixture(autouse=True)
def _clean_proxy_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for var in ("HTTPS_PROXY", "https_proxy", "HTTP_PROXY", "http_proxy", "NO_PROXY", "no_proxy"):
        monkeypatch.delenv(var, raising=False)


def _proxies_for(session: requests.Session, url: str) -> dict[str, str]:
    return session.merge_environment_settings(url, {}, None, None, None)["proxies"]


def test_no_proxy_env_means_no_proxies() -> None:
    assert ps.build_session().proxies == {}


def test_proxy_applied_to_ordinary_hosts(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HTTPS_PROXY", "http://proxy.example:3128")
    monkeypatch.setenv("NO_PROXY", "localhost,127.0.0.1")
    proxies = _proxies_for(ps.build_session(), "https://do215.com/events")
    assert proxies["https"] == "http://proxy.example:3128"


def test_no_proxy_hosts_bypass_the_proxy(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HTTPS_PROXY", "http://proxy.example:3128")
    monkeypatch.setenv("NO_PROXY", "localhost,127.0.0.1")
    assert _proxies_for(ps.build_session(), "http://127.0.0.1:8000/sample.json") == {}


# --- retries (the same policy as src/lib/http.ts's get()) ---


@pytest.fixture
def sleeps(monkeypatch: pytest.MonkeyPatch) -> list[float]:
    """Records the waits urllib3's Retry asks for, without waiting."""
    recorded: list[float] = []
    monkeypatch.setattr(
        "urllib3.util.retry.time", SimpleNamespace(sleep=recorded.append, time=time.time)
    )
    return recorded


@pytest.fixture
def server() -> Iterator[tuple[str, list[dict[str, str]]]]:
    """Plays a script of responses given in the X-Script header: one entry per
    attempt, `stall`, `cut`, `ok`, or `<status>[:<Retry-After>]`; past the end, 200."""
    hits: list[dict[str, str]] = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            hits.append(dict(self.headers))
            script = self.headers.get("X-Script", "").split(",")
            step = script[len(hits) - 1] if len(hits) <= len(script) else "ok"
            if step == "stall":
                time.sleep(0.3)  # longer than the test's read timeout
                return
            if step == "cut":
                self.send_response(200)
                self.send_header("Content-Length", "10")
                self.end_headers()
                self.wfile.write(b"half")
                return
            status, _, retry_after = ("200" if step == "ok" else step).partition(":")
            self.send_response(int(status))
            if retry_after:
                self.send_header("Retry-After", retry_after)
            self.send_header("Content-Length", "2")
            self.end_headers()
            self.wfile.write(b"ok")

        def log_message(self, *args: object) -> None:
            pass

    # Threading, so a stalled handler doesn't hold up the retry behind it.
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=httpd.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True).start()
    try:
        yield f"http://127.0.0.1:{httpd.server_port}/", hits
    finally:
        httpd.shutdown()


def test_succeeds_after_a_timeout(server: tuple[str, list], sleeps: list[float]) -> None:
    url, hits = server
    response = ps.build_session().get(url, headers={"X-Script": "stall"}, timeout=0.1)
    assert response.status_code == 200
    assert len(hits) == 2
    assert sleeps == [1]


def test_succeeds_after_a_429_honouring_a_short_retry_after(
    server: tuple[str, list], sleeps: list[float]
) -> None:
    url, hits = server
    response = ps.build_session().get(url, headers={"X-Script": "429:5"})
    assert response.status_code == 200
    assert len(hits) == 2
    assert sleeps == [5]


def test_gives_up_after_3_attempts_backing_off_1s_then_2s(
    server: tuple[str, list], sleeps: list[float]
) -> None:
    url, hits = server
    response = ps.build_session().get(url, headers={"X-Script": "503,502,500"})
    assert len(hits) == 3
    assert sleeps == [1, 2]
    with pytest.raises(requests.HTTPError, match="500"):
        response.raise_for_status()


def test_never_retries_a_404(server: tuple[str, list], sleeps: list[float]) -> None:
    url, hits = server
    assert ps.build_session().get(url, headers={"X-Script": "404"}).status_code == 404
    assert len(hits) == 1
    assert sleeps == []


def test_retry_after_over_the_cap_fails_at_once(
    server: tuple[str, list], sleeps: list[float]
) -> None:
    url, hits = server
    with pytest.raises(ps.RateLimitedError, match="120"):
        ps.build_session().get(url, headers={"X-Script": "429:120"})
    assert len(hits) == 1
    assert sleeps == []


def test_retries_a_body_that_breaks_off(
    server: tuple[str, list], monkeypatch: pytest.MonkeyPatch
) -> None:
    waits: list[float] = []
    monkeypatch.setattr(ps, "time", SimpleNamespace(sleep=waits.append, monotonic=time.monotonic))
    url, hits = server
    assert ps.build_session().get(url, headers={"X-Script": "cut,cut"}).text == "ok"
    assert len(hits) == 3
    assert waits == [1, 2]


def test_stops_asking_once_the_time_budget_is_spent(server: tuple[str, list]) -> None:
    url, hits = server
    session = ps.build_session()
    headers = {"X-Script": "ok"}
    with ps.time_budget(60):
        session.get(url, headers=headers)
    with ps.time_budget(0), pytest.raises(ps.RateLimitedError, match="time budget"):
        session.get(url, headers=headers)
    session.get(url, headers=headers)  # no budget outside the block
    assert len(hits) == 2


def test_retry_false_makes_one_attempt(server: tuple[str, list], sleeps: list[float]) -> None:
    url, hits = server
    assert ps.build_session(retry=False).get(url, headers={"X-Script": "503"}).status_code == 503
    assert len(hits) == 1
