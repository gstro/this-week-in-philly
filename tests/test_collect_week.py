"""Tests for scripts/collect_week.py.

Mostly partial_failure_note() -- the rest of collect_week.py is CLI
orchestration (real network fetches, filesystem writes) exercised
manually, not in this suite, matching test_collect_source.py's offline/live
split.
"""

import datetime
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

import collect_week
from collect_week import partial_failure_note


def test_no_failures_returns_none() -> None:
    assert partial_failure_note([]) is None


def test_one_failure_is_shown_in_full() -> None:
    note = partial_failure_note(["trakt-film-releases calendar page (token=None) (HttpError 500)"])
    assert note == "partial -- 1 request(s) failed: trakt-film-releases calendar page (token=None) (HttpError 500)"


def test_a_few_failures_are_all_shown() -> None:
    note = partial_failure_note(["a (err)", "b (err)", "c (err)"])
    assert note == "partial -- 3 request(s) failed: a (err); b (err); c (err)"


def test_many_failures_are_capped_with_a_remainder_count() -> None:
    """do215's per-day loop can in principle fail every one of a week's 7
    days -- the note must stay bounded rather than growing unboundedly into
    the committed manifest."""
    failures = [f"day-{i} (err)" for i in range(7)]
    note = partial_failure_note(failures)
    assert note == "partial -- 7 request(s) failed: day-0 (err); day-1 (err); day-2 (err); +4 more"


def test_collect_simple_parses_a_page_longer_than_200k_chars(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Regression: a 200,000-char fetch cap cut cinéSPEAK's page before its
    first event (~268,000 chars in on 2026-12-25), so it parsed none. The
    page here is the trimmed real capture behind 300,000 chars of padding."""
    page = "<!--" + "x" * 300_000 + "-->" + (
        Path(__file__).parent / "fixtures" / "parse_events" / "cinespeak-2026-12-25.html"
    ).read_text()
    monkeypatch.setattr(collect_week, "fetch_raw", lambda _url, max_chars: page[:max_chars])
    count = collect_week.collect_simple(
        tmp_path, "cinespeak", "cinéSPEAK", "https://cinespeak.org/cinema/", "cinespeak",
        datetime.date(2027, 1, 11), datetime.date(2027, 1, 17),
    )
    assert count == 1
    assert json.loads((tmp_path / "cinespeak.json").read_text())["events"][0]["date"] == "2027-01-12"
