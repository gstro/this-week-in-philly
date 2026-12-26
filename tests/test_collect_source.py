"""Tests for scripts/collect_source.py.

Offline unit tests only, via a fake requests.Session (no real HTTP) --
matching the network/offline split used elsewhere (e.g. test_fetch_raw.py).
Live network behavior is exercised manually, not in this suite: this module
owns fetch *orchestration* (pagination, per-day looping, partial-failure
handling), which is the part that's safe and fast to test with canned
responses; the parser it hands merged results to (event_parsers.do215) has
its own real-fixture-based tests in test_parse_events.py.
"""

import datetime
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

from collect_source import (
    RAW_WRAPPERS,
    FetchResult,
    _fetch_do215_day,
    build_output,
    collect_do215,
    collect_lightbox,
    collect_philadelphia_film_society,
    collect_wxpn,
)
from event_parsers import ParseError
from proxy_session import RateLimitedError


class _FakeResponse:
    def __init__(
        self,
        payload: dict | list | None = None,
        status_error: Exception | None = None,
        headers: dict[str, str] | None = None,
        text: str | None = None,
    ) -> None:
        self._payload = payload
        self._status_error = status_error
        self.headers = headers or {}
        self.text = text or ""

    def raise_for_status(self) -> None:
        if self._status_error:
            raise self._status_error

    def json(self) -> dict | list:
        assert self._payload is not None
        return self._payload


class _FakeSession:
    """Maps exact URLs to canned responses (or exceptions raised on .get itself)."""

    def __init__(self, responses: dict[str, _FakeResponse | Exception]) -> None:
        self.responses = responses
        self.requested_urls: list[str] = []

    def get(self, url: str, headers: dict, timeout: int) -> _FakeResponse:
        self.requested_urls.append(url)
        result = self.responses.get(url)
        if result is None:
            raise AssertionError(f"unexpected URL requested: {url}")
        if isinstance(result, Exception):
            raise result
        return result


def _event(event_id: int) -> dict:
    return {"id": event_id, "title": f"Event {event_id}"}


# --- _fetch_do215_day: pagination ---


def test_fetch_day_stops_at_total_pages() -> None:
    day = datetime.date(2026, 8, 5)
    base = "https://do215.com/events/2026/8/5.json"
    session = _FakeSession(
        {
            base: _FakeResponse({"events": [_event(1)], "paging": {"total_pages": 2}}),
            f"{base}?page=2": _FakeResponse({"events": [_event(2)], "paging": {"total_pages": 2}}),
        }
    )
    events, failed = _fetch_do215_day(session, day)
    assert [e["id"] for e in events] == [1, 2]
    assert failed == []
    assert session.requested_urls == [base, f"{base}?page=2"]


def test_fetch_day_respects_max_pages_cap() -> None:
    day = datetime.date(2026, 8, 5)
    base = "https://do215.com/events/2026/8/5.json"
    # Claims 99 total pages, but the loop must stop at _MAX_PAGES_PER_DAY (6).
    responses = {base: _FakeResponse({"events": [_event(1)], "paging": {"total_pages": 99}})}
    for page in range(2, 8):
        responses[f"{base}?page={page}"] = _FakeResponse({"events": [_event(page)], "paging": {"total_pages": 99}})
    session = _FakeSession(responses)
    events, _failed = _fetch_do215_day(session, day)
    assert len(events) == 6


def test_fetch_day_records_failed_page_and_continues() -> None:
    day = datetime.date(2026, 8, 5)
    base = "https://do215.com/events/2026/8/5.json"
    session = _FakeSession(
        {
            base: _FakeResponse({"events": [_event(1)], "paging": {"total_pages": 2}}),
            f"{base}?page=2": ConnectionError("boom"),
        }
    )
    events, failed = _fetch_do215_day(session, day)
    assert [e["id"] for e in events] == [1]
    assert len(failed) == 1
    assert "page=2" in failed[0]


def test_fetch_day_all_pages_fail_returns_empty_with_failures_recorded() -> None:
    day = datetime.date(2026, 8, 5)
    base = "https://do215.com/events/2026/8/5.json"
    session = _FakeSession({base: ConnectionError("down")})
    events, failed = _fetch_do215_day(session, day)
    assert events == []
    assert len(failed) == 1


# --- collect_do215: day-by-day looping ---


def test_collect_do215_loops_every_day_in_window(monkeypatch: pytest.MonkeyPatch) -> None:
    seen_days: list[datetime.date] = []

    def fake_fetch_day(_session: object, day: datetime.date) -> tuple[list[dict], list[str]]:
        seen_days.append(day)
        return [_event(day.day)], []

    monkeypatch.setattr("collect_source._fetch_do215_day", fake_fetch_day)
    monkeypatch.setattr("collect_source.build_session", lambda: object())

    result = collect_do215(datetime.date(2026, 8, 3), datetime.date(2026, 8, 9))
    assert seen_days == [datetime.date(2026, 8, 3) + datetime.timedelta(days=i) for i in range(7)]
    assert len(result.raw_events) == 7
    assert result.failed_requests == []


def test_collect_do215_aggregates_failures_across_days(monkeypatch: pytest.MonkeyPatch) -> None:
    def fake_fetch_day(_session: object, day: datetime.date) -> tuple[list[dict], list[str]]:
        if day.day == 5:
            return [], ["some-url (error)"]
        return [_event(day.day)], []

    monkeypatch.setattr("collect_source._fetch_do215_day", fake_fetch_day)
    monkeypatch.setattr("collect_source.build_session", lambda: object())

    result = collect_do215(datetime.date(2026, 8, 3), datetime.date(2026, 8, 9))
    assert len(result.raw_events) == 6  # 7 days minus the one that failed
    assert result.failed_requests == ["some-url (error)"]


def test_collect_do215_stops_after_a_retry_after_over_the_cap(monkeypatch: pytest.MonkeyPatch) -> None:
    seen_days: list[datetime.date] = []

    def fake_fetch_day(_session: object, day: datetime.date) -> tuple[list[dict], list[str]]:
        seen_days.append(day)
        if day.day == 5:
            raise RateLimitedError("wait 120")
        return [_event(day.day)], []

    monkeypatch.setattr("collect_source._fetch_do215_day", fake_fetch_day)
    monkeypatch.setattr("collect_source.build_session", lambda: object())

    result = collect_do215(datetime.date(2026, 8, 3), datetime.date(2026, 8, 9))
    assert [d.day for d in seen_days] == [3, 4, 5]
    assert [e["id"] for e in result.raw_events] == [3, 4]
    assert result.failed_requests == ["do215 2026-08-05 (wait 120)"]


def test_fetch_day_lets_a_rate_limit_through() -> None:
    base = "https://do215.com/events/2026/8/5.json"
    with pytest.raises(RateLimitedError):
        _fetch_do215_day(_FakeSession({base: RateLimitedError("wait 120")}), datetime.date(2026, 8, 5))


# --- build_output ---


def test_build_output_shape() -> None:
    output = build_output("Do215", [])
    assert output["source"] == "Do215"
    assert output["events"] == []
    assert "collected_at" in output
    # Round-trips through JSON cleanly (this is what gets written to disk).
    json.dumps(output)


def test_fetch_result_is_a_plain_dataclass() -> None:
    result = FetchResult(raw_events=[_event(1)], failed_requests=[])
    assert result.raw_events == [_event(1)]


# --- collect_wxpn: server-side date window, pagination via total_pages ---

_WXPN_BASE = "https://xpn.org/wp-json/tribe/events/v1/events?per_page=50"


def _wxpn_url(page: int) -> str:
    return f"{_WXPN_BASE}&page={page}&start_date=2026-10-19&end_date=2026-10-25"


def _wxpn_page(events: list[dict], total_pages: int = 1) -> _FakeResponse:
    return _FakeResponse({"events": events, "total": len(events), "total_pages": total_pages})


def test_collect_wxpn_pages_until_total_pages(monkeypatch: pytest.MonkeyPatch) -> None:
    session = _FakeSession({_wxpn_url(1): _wxpn_page([_event(1)], 2), _wxpn_url(2): _wxpn_page([_event(2)], 2)})
    monkeypatch.setattr("collect_source.build_session", lambda: session)

    result = collect_wxpn(datetime.date(2026, 10, 19), datetime.date(2026, 10, 25))
    assert [e["id"] for e in result.raw_events] == [1, 2]
    assert result.failed_requests == []


def test_collect_wxpn_respects_max_pages_cap(monkeypatch: pytest.MonkeyPatch) -> None:
    session = _FakeSession({_wxpn_url(page): _wxpn_page([_event(page)], 99) for page in range(1, 10)})
    monkeypatch.setattr("collect_source.build_session", lambda: session)

    result = collect_wxpn(datetime.date(2026, 10, 19), datetime.date(2026, 10, 25))
    assert len(result.raw_events) == 6  # _MAX_PAGES_WXPN


def test_collect_wxpn_garbage_page_count_means_no_further_pages(monkeypatch: pytest.MonkeyPatch) -> None:
    session = _FakeSession({_wxpn_url(1): _FakeResponse({"events": [_event(1)], "total_pages": "lots"})})
    monkeypatch.setattr("collect_source.build_session", lambda: session)

    result = collect_wxpn(datetime.date(2026, 10, 19), datetime.date(2026, 10, 25))
    assert [e["id"] for e in result.raw_events] == [1]


def test_collect_wxpn_stops_paging_after_a_retry_after_over_the_cap(monkeypatch: pytest.MonkeyPatch) -> None:
    session = _FakeSession({_wxpn_url(1): _wxpn_page([_event(1)], 3), _wxpn_url(2): RateLimitedError("wait 120")})
    monkeypatch.setattr("collect_source.build_session", lambda: session)

    result = collect_wxpn(datetime.date(2026, 10, 19), datetime.date(2026, 10, 25))
    assert session.requested_urls == [_wxpn_url(1), _wxpn_url(2)]
    assert [e["id"] for e in result.raw_events] == [1]
    assert result.failed_requests == [f"{_wxpn_url(2)} (wait 120)"]


def test_collect_wxpn_records_failure_when_response_has_no_events_array(monkeypatch: pytest.MonkeyPatch) -> None:
    session = _FakeSession({_wxpn_url(1): _FakeResponse({"code": "rest_no_route"})})
    monkeypatch.setattr("collect_source.build_session", lambda: session)

    result = collect_wxpn(datetime.date(2026, 10, 19), datetime.date(2026, 10, 25))
    assert result.raw_events == []
    assert len(result.failed_requests) == 1


# --- RAW_WRAPPERS: each source's parser gets the shape it expects ---


def test_raw_wrappers_do215_wraps_in_events_object() -> None:
    wrapped = RAW_WRAPPERS["do215"]([_event(1)])
    assert json.loads(wrapped) == {"events": [_event(1)]}


def test_raw_wrappers_wxpn_is_a_bare_array() -> None:
    wrapped = RAW_WRAPPERS["wxpn"]([_event(1)])
    assert json.loads(wrapped) == [_event(1)]


# --- collect_lightbox: two-stage index-then-details ---

_LIGHTBOX_HOME = "https://www.lightboxfilmcenter.org/"
_LIGHTBOX_INDEX_HTML = """
<li data-hook="events-card">
  <a data-hook="title" href="https://www.lightboxfilmcenter.org/events/movie-a">Movie A</a>
</li>
<li data-hook="events-card">
  <a data-hook="title" href="https://www.lightboxfilmcenter.org/events/movie-b">Movie B</a>
</li>
"""


def test_collect_lightbox_fetches_index_then_every_detail_page(monkeypatch: pytest.MonkeyPatch) -> None:
    session = _FakeSession(
        {
            _LIGHTBOX_HOME: _FakeResponse(text=_LIGHTBOX_INDEX_HTML),
            "https://www.lightboxfilmcenter.org/events/movie-a": _FakeResponse(text="<html>A detail</html>"),
            "https://www.lightboxfilmcenter.org/events/movie-b": _FakeResponse(text="<html>B detail</html>"),
        }
    )
    monkeypatch.setattr("collect_source.build_session", lambda: session)

    result = collect_lightbox(datetime.date(2026, 8, 3), datetime.date(2026, 8, 9))
    assert len(result.raw_events) == 2
    assert result.raw_events[0] == {
        "title": "Movie A",
        "href": "https://www.lightboxfilmcenter.org/events/movie-a",
        "detail_html": "<html>A detail</html>",
    }
    assert result.failed_requests == []


def test_collect_lightbox_stops_fetching_details_after_a_retry_after_over_the_cap(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    session = _FakeSession(
        {
            _LIGHTBOX_HOME: _FakeResponse(text=_LIGHTBOX_INDEX_HTML),
            "https://www.lightboxfilmcenter.org/events/movie-a": RateLimitedError("wait 120"),
        }
    )
    monkeypatch.setattr("collect_source.build_session", lambda: session)

    result = collect_lightbox(datetime.date(2026, 8, 3), datetime.date(2026, 8, 9))
    assert session.requested_urls == [_LIGHTBOX_HOME, "https://www.lightboxfilmcenter.org/events/movie-a"]
    assert [e["detail_html"] for e in result.raw_events] == [None, None]  # both films kept
    assert result.failed_requests == ["https://www.lightboxfilmcenter.org/events/movie-a (wait 120)"]


def test_collect_lightbox_raises_parse_error_when_index_structurally_broken(monkeypatch: pytest.MonkeyPatch) -> None:
    session = _FakeSession({_LIGHTBOX_HOME: _FakeResponse(text="<html><body>no cards here</body></html>")})
    monkeypatch.setattr("collect_source.build_session", lambda: session)

    with pytest.raises(ParseError):
        collect_lightbox(datetime.date(2026, 8, 3), datetime.date(2026, 8, 9))


def test_collect_lightbox_raises_parse_error_when_index_fetch_fails_entirely(monkeypatch: pytest.MonkeyPatch) -> None:
    session = _FakeSession({_LIGHTBOX_HOME: ConnectionError("down")})
    monkeypatch.setattr("collect_source.build_session", lambda: session)

    with pytest.raises(ParseError):
        collect_lightbox(datetime.date(2026, 8, 3), datetime.date(2026, 8, 9))


def test_collect_lightbox_records_failure_for_one_broken_detail_page_but_keeps_going(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    session = _FakeSession(
        {
            _LIGHTBOX_HOME: _FakeResponse(text=_LIGHTBOX_INDEX_HTML),
            "https://www.lightboxfilmcenter.org/events/movie-a": _FakeResponse(text="<html>A detail</html>"),
            "https://www.lightboxfilmcenter.org/events/movie-b": ConnectionError("timeout"),
        }
    )
    monkeypatch.setattr("collect_source.build_session", lambda: session)

    result = collect_lightbox(datetime.date(2026, 8, 3), datetime.date(2026, 8, 9))
    assert len(result.raw_events) == 2  # both candidates still appear...
    movie_b = next(e for e in result.raw_events if e["title"] == "Movie B")
    assert movie_b["detail_html"] is None  # ...but B's detail_html is None, not fabricated content
    assert len(result.failed_requests) == 1


# --- collect_philadelphia_film_society: 3 venues x 2 sample days, isolated ---


def test_collect_pfs_fetches_all_3_venues_on_wednesday_and_saturday(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[str] = []

    def fake_fetch_text(url: str, wait_ms: int, max_chars: int) -> str:
        calls.append(url)
        return f"rendered:{url}"

    monkeypatch.setattr("collect_source.fetch_text", fake_fetch_text)

    result = collect_philadelphia_film_society(datetime.date(2026, 8, 3), datetime.date(2026, 8, 9))
    assert len(result.raw_events) == 6  # 3 venues x 2 days
    assert result.failed_requests == []
    # week_start=Monday 2026-08-03 -> Wed=08-05, Sat=08-08
    dates = {e["context_date"] for e in result.raw_events}
    assert dates == {"2026-08-05", "2026-08-08"}
    venues = {e["venue_name"] for e in result.raw_events}
    assert venues == {"PFS Film Society Center", "PFS Bourse Theater", "PFS East Theater"}
    assert all("?date=" in url for url in calls)


def test_collect_pfs_isolates_one_venue_days_failure_from_the_others(monkeypatch: pytest.MonkeyPatch) -> None:
    def fake_fetch_text(url: str, wait_ms: int, max_chars: int) -> str:
        if "bourse" in url and "2026-08-08" in url:
            raise TimeoutError("hung")
        return f"rendered:{url}"

    monkeypatch.setattr("collect_source.fetch_text", fake_fetch_text)

    result = collect_philadelphia_film_society(datetime.date(2026, 8, 3), datetime.date(2026, 8, 9))
    assert len(result.raw_events) == 6  # the failed fetch still gets an entry...
    failed_entry = next(e for e in result.raw_events if "bourse" in e["theater_url"] and e["context_date"] == "2026-08-08")
    assert failed_entry["rendered_text"] is None  # ...but with rendered_text=None, not fabricated content
    assert len(result.failed_requests) == 1
    # The other 5 fetches must still have succeeded.
    assert sum(1 for e in result.raw_events if e["rendered_text"] is not None) == 5
