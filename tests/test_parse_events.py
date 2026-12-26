"""Tests for scripts/event_parsers/.

(File name predates scripts/parse_events.py's removal -- it was the thin CLI
wrapper around these parsers, deleted for having zero production-path
reference; collect_week.py calls event_parsers.PARSERS directly in-process
rather than through that CLI. Its own build_output/main tests went with it.)

All fixtures are small, hand-crafted excerpts that mirror real markup/feed
shapes captured from live sources (2026-07-21) -- not full page dumps, which
would be hundreds of KB for some of these sources. Each fixture includes at
least one event inside the test week (2026-07-20 to 2026-07-26) and one
outside it, to exercise date filtering explicitly.

The ParseError tests are the most important ones here: they cover the exact
failure mode that made the R5 Productions bug invisible in production (a
parser that finds zero of its expected container elements should raise, not
return a plausible-looking empty list) -- see event_parsers/base.py for the
incident this guards against.
"""

import datetime
import gzip
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
from event_parsers import ParseError
from event_parsers import cinespeak as cinespeak_parser
from event_parsers import do215 as do215_parser
from event_parsers import gcal as gcal_parser
from event_parsers import lightbox as lightbox_parser
from event_parsers import luma as luma_parser
from event_parsers import meetup as meetup_parser
from event_parsers import philadelphia_film_society as philadelphia_film_society_parser
from event_parsers import philamoca as philamoca_parser
from event_parsers import philly_ask_a_punk as philly_ask_a_punk_parser
from event_parsers import philly_shows as philly_shows_parser
from event_parsers import phillygoth as phillygoth_parser
from event_parsers import r5_productions as r5_productions_parser
from event_parsers import the_rotunda as the_rotunda_parser
from event_parsers import wxpn as wxpn_parser
from event_parsers.base import resolve_year
from proxy_session import RateLimitedError

FIXTURES_DIR = Path(__file__).resolve().parent / "fixtures" / "parse_events"
WEEK_START = datetime.date(2026, 7, 20)
WEEK_END = datetime.date(2026, 7, 26)


def _read(name: str) -> str:
    return (FIXTURES_DIR / name).read_text()


# ---------------------------------------------------------------------------
# base.resolve_year -- shared by r5-productions and phillygoth, both of
# which parse a source date with no year in the text
# ---------------------------------------------------------------------------


def test_resolve_year_picks_week_starts_own_year_in_the_ordinary_case() -> None:
    assert resolve_year(7, 22, datetime.date(2026, 7, 20)) == 2026


def test_resolve_year_rolls_forward_across_a_dec_jan_boundary() -> None:
    # week_start is 2026-12-28; "Jan 1" is much closer to 2027-01-01 than
    # to 2026-01-01 (a year away), so it must resolve to 2027.
    assert resolve_year(1, 1, datetime.date(2026, 12, 28)) == 2027


def test_resolve_year_rolls_backward_across_a_dec_jan_boundary() -> None:
    # Symmetric case: week_start is 2027-01-01; "Dec 30" is much closer to
    # 2026-12-30 than to 2027-12-30 (a year away).
    assert resolve_year(12, 30, datetime.date(2027, 1, 1)) == 2026


def test_resolve_year_returns_none_for_feb_29_outside_a_leap_year() -> None:
    # week_start=2026 means the 3 candidate years are 2025, 2026, 2027 --
    # none of which is a leap year (2028 is next, but out of range), so
    # Feb 29 is invalid in all three and there's no date to resolve to.
    assert resolve_year(2, 29, datetime.date(2026, 6, 1)) is None


# ---------------------------------------------------------------------------
# r5-productions
# ---------------------------------------------------------------------------


def test_r5_productions_filters_to_target_week() -> None:
    events = r5_productions_parser.parse(_read("r5-productions.html"), WEEK_START, WEEK_END)
    assert len(events) == 2
    assert {e["date"] for e in events} == {"2026-07-22", "2026-07-24"}


def test_r5_productions_combines_tagline_and_title() -> None:
    events = r5_productions_parser.parse(_read("r5-productions.html"), WEEK_START, WEEK_END)
    pavements = next(e for e in events if "PAVEMENTS" in e["title"])
    assert pavements["title"] == "WXPN 88.5 Welcomes | PAVEMENTS (2024)"
    assert pavements["venue"] == "PhilaMOCA"
    assert pavements["cost"] == "$15.39"


def test_r5_productions_raises_on_structural_mismatch() -> None:
    with pytest.raises(ParseError):
        r5_productions_parser.parse("<html><body>no events here</body></html>", WEEK_START, WEEK_END)


def test_r5_productions_resolves_year_across_a_dec_jan_boundary() -> None:
    # Regression test for a real bug: this parser used to assume
    # week_start.year for every event, since the source's date text never
    # includes a year ("Fri, Jan 1"). For a week spanning New Year's, that
    # silently assigned "Jan 1" to the *departing* year (2026) instead of
    # the correct one (2027) -- either landing the event a year in the
    # past or (as here) dropping it from the week-window filter entirely.
    html = """
    <div class="rhp-event">
      <div id="eventDate">Fri, Jan 1</div>
      <div class="rhp-event-info rhp-event__info--list">
        <a id="eventTitle" href="https://r5productions.com/event/nye-show/"><h2 class="rhp-event__title--list">New Year's Show</h2></a>
        <span class="rhp-event__time-text--list">8 pm</span>
        <span class="rhp-event__cost-text--list">$20</span>
        <a class="venueLink" title="First Unitarian Church">First Unitarian Church</a>
      </div>
    </div>
    """
    week_start = datetime.date(2026, 12, 28)
    week_end = datetime.date(2027, 1, 3)
    events = r5_productions_parser.parse(html, week_start, week_end)
    assert len(events) == 1
    assert events[0]["date"] == "2027-01-01"


# ---------------------------------------------------------------------------
# philamoca
# ---------------------------------------------------------------------------


def test_philamoca_filters_to_target_week() -> None:
    events = philamoca_parser.parse(_read("philamoca.html"), WEEK_START, WEEK_END)
    assert len(events) == 1
    assert events[0]["title"] == "Philadelphia Psychotronic Film Society"
    assert events[0]["cost"] == "$5 At Door"
    assert events[0]["date"] == "2026-07-20"


def test_philamoca_raises_on_structural_mismatch() -> None:
    with pytest.raises(ParseError):
        philamoca_parser.parse("<html><body>nothing</body></html>", WEEK_START, WEEK_END)


# ---------------------------------------------------------------------------
# phillygoth -- the thoroughness regression this exists to prevent
# ---------------------------------------------------------------------------


def test_phillygoth_extracts_every_event_in_window() -> None:
    events = phillygoth_parser.parse(_read("phillygoth.html"), WEEK_START, WEEK_END)
    # A live run previously under-collected this exact source (2 written when
    # 7+ were in the window) by reading manually and stopping early. This
    # fixture has 4 in-window events out of 5 total -- confirms the parser
    # gets all of them, not just the first couple.
    assert len(events) == 4
    titles = {e["title"] for e in events}
    assert titles == {
        "Stabbing Westward, Priest, & Acumen Nation",
        "Death Disco",
        "Heathen Playhouse: Carnal Carnival",
        "Phoenixville PRFM",
    }


def test_phillygoth_raises_on_structural_mismatch() -> None:
    with pytest.raises(ParseError):
        phillygoth_parser.parse("<html><body>nothing</body></html>", WEEK_START, WEEK_END)


def test_phillygoth_resolves_year_across_a_dec_jan_boundary_when_year_is_absent() -> None:
    # Regression test for a real bug: when the date text has no year (the
    # regex's year group is optional), this parser used to assume
    # week_start.year for every event. For a week spanning New Year's,
    # that silently assigned "January 1" to the *departing* year (2026)
    # instead of the correct one (2027).
    html = """
    <div class="em-event em-item">
      <h3 class="em-item-title"><a href="https://phillygoth.net/events/nye/">New Year's Show</a></h3>
      <div class="em-event-date">January 1</div>
      <div class="em-event-location"><a href="https://phillygoth.net/locations/x/">Some Venue</a></div>
    </div>
    """
    week_start = datetime.date(2026, 12, 28)
    week_end = datetime.date(2027, 1, 3)
    events = phillygoth_parser.parse(html, week_start, week_end)
    assert len(events) == 1
    assert events[0]["date"] == "2027-01-01"


def test_phillygoth_trusts_an_explicit_year_when_the_source_provides_one() -> None:
    # An explicit year in the source text must never be overridden by
    # resolve_year's nearest-year heuristic.
    html = """
    <div class="em-event em-item">
      <h3 class="em-item-title"><a href="https://phillygoth.net/events/x/">Explicit Year Show</a></h3>
      <div class="em-event-date">December 30, 2026</div>
      <div class="em-event-location"><a href="https://phillygoth.net/locations/x/">Some Venue</a></div>
    </div>
    """
    events = phillygoth_parser.parse(html, datetime.date(2026, 12, 28), datetime.date(2027, 1, 3))
    assert len(events) == 1
    assert events[0]["date"] == "2026-12-30"


# ---------------------------------------------------------------------------
# philly-shows.com
# ---------------------------------------------------------------------------


def test_philly_shows_filters_to_target_week() -> None:
    events = philly_shows_parser.parse(_read("philly-shows.html"), WEEK_START, WEEK_END)
    assert len(events) == 1
    assert events[0]["venue"] == "Bonks Bar -3467 Richmond Street, Phila Pa 19134"
    assert events[0]["time"] == "7:00 PM"
    assert events[0]["cost"] == "$20"


def test_philly_shows_raises_on_structural_mismatch() -> None:
    with pytest.raises(ParseError):
        philly_shows_parser.parse("<html><body>nothing</body></html>", WEEK_START, WEEK_END)


def test_philly_shows_returns_empty_on_the_sites_own_confirmed_empty_marker() -> None:
    """Regression for a real 2026-08-30 site change: philly-shows.com's
    Webflow CMS collection now renders `div.w-dyn-empty` with no
    `div.showblock` anywhere on the page when it has zero shows listed --
    verified against a live fetch. That is the site confirming its own list
    is empty, not markup we fail to recognize, so it must not raise."""
    events = philly_shows_parser.parse(_read("philly-shows-empty-collection.html"), WEEK_START, WEEK_END)
    assert events == []


def test_philly_shows_reads_the_hero_slider() -> None:
    """Regression: the page published 2026-09-07 (still live, byte-identical,
    on 2026-12-25) featured its October 10 show only in the hero slider, so
    the 2026-10-05 week collected 0 from it."""
    html = gzip.decompress((FIXTURES_DIR / "real" / "philly-shows.html.gz").read_bytes()).decode()
    events = philly_shows_parser.parse(html, datetime.date(2026, 10, 5), datetime.date(2026, 10, 11))
    assert [(e["date"], e["time"], e["title"]) for e in events] == [
        ("2026-10-10", "1:00 PM", "Missing Link, King Nine, Criminal Instinct, Morning Again and more!")
    ]
    assert events[0]["venue"].startswith("Warehouse on Watts - The Loft")
    assert events[0]["url"].startswith("https://www.tixr.com/")
    # The site lists nothing for New Year's week.
    assert philly_shows_parser.parse(html, datetime.date(2026, 12, 28), datetime.date(2027, 1, 3)) == []


def test_philly_shows_reads_the_hero_when_the_main_list_is_empty() -> None:
    events = philly_shows_parser.parse(
        _read("philly-shows-empty-collection.html"), datetime.date(2026, 10, 12), datetime.date(2026, 10, 18)
    )
    assert [(e["date"], e["title"]) for e in events] == [("2026-10-15", "Bayway at Upper Darby American Legion Post 214")]


def test_philly_shows_drops_a_hero_that_repeats_a_showblock() -> None:
    hero = '<div class="herotext"><div class="datevenue"><div>July 21, 2026 7:00 PM</div><div>|</div><div>Bonks Bar</div></div><h1>Liberty &amp; Justice, XL Bully, The Uprise</h1></div>'
    events = philly_shows_parser.parse(hero + _read("philly-shows.html"), WEEK_START, WEEK_END)
    assert len(events) == 1
    assert events[0]["cost"] == "$20"


def test_philly_shows_keeps_an_early_and_a_late_show() -> None:
    show = '<div class="showblock"><h3>Same Band</h3><p class="showdatevenue">July 21, 2026 {}</p><p class="showdatevenue">Bonks Bar</p></div>'
    hero = '<div class="herotext"><div class="datevenue"><div>July 21, 2026 6:00 PM</div><div>|</div><div>Bonks Bar</div></div><h1>Same Band</h1></div>'
    events = philly_shows_parser.parse(show.format("6:00 PM") + show.format("9:30 PM") + hero, WEEK_START, WEEK_END)
    assert [e["time"] for e in events] == ["6:00 PM", "9:30 PM"]


# ---------------------------------------------------------------------------
# the-rotunda
# ---------------------------------------------------------------------------


def test_the_rotunda_filters_to_target_week_and_skips_notmonth() -> None:
    events = the_rotunda_parser.parse(
        _read("the-rotunda.html"), WEEK_START, WEEK_END, context_date=datetime.date(2026, 7, 1)
    )
    assert len(events) == 2
    assert {e["date"] for e in events} == {"2026-07-20", "2026-07-21"}
    assert all(e["venue"].startswith("The Rotunda") for e in events)


def test_the_rotunda_raises_without_context_date() -> None:
    with pytest.raises(ParseError):
        the_rotunda_parser.parse(_read("the-rotunda.html"), WEEK_START, WEEK_END)


def test_the_rotunda_raises_on_structural_mismatch() -> None:
    with pytest.raises(ParseError):
        the_rotunda_parser.parse(
            "<html><body>nothing</body></html>", WEEK_START, WEEK_END, context_date=datetime.date(2026, 7, 1)
        )


# ---------------------------------------------------------------------------
# philly-ask-a-punk
# ---------------------------------------------------------------------------


def test_philly_ask_a_punk_filters_and_handles_multidate() -> None:
    events = philly_ask_a_punk_parser.parse(_read("philly-ask-a-punk.json"), WEEK_START, WEEK_END)
    titles = {e["title"] for e in events}
    assert titles == {"BLEEDER (BMG), LOVERGIRL (MPLS), MYSTERY DUNGEONS, B00B", "Multi-day Festival"}


def test_philly_ask_a_punk_raises_on_invalid_json() -> None:
    with pytest.raises(ParseError):
        philly_ask_a_punk_parser.parse("not json", WEEK_START, WEEK_END)


def test_philly_ask_a_punk_raises_on_non_array_json() -> None:
    with pytest.raises(ParseError):
        philly_ask_a_punk_parser.parse('{"not": "an array"}', WEEK_START, WEEK_END)


def test_philly_ask_a_punk_uses_correct_offset_across_the_edt_est_transition() -> None:
    # Regression test for a real bug: this parser used to hardcode a -4h
    # (EDT) offset with no DST branch, silently an hour off from
    # 2026-11-01 (when DST ends) through the following March. Both
    # timestamps below encode 8pm UTC (1785960000 = 2026-08-05T20:00:00Z,
    # 1794772800 = 2026-11-15T20:00:00Z); a fixed -4h offset would report
    # the November event as 4:00 PM instead of the correct 3:00 PM.
    raw = json.dumps(
        [
            {"title": "Summer Show (EDT)", "start_datetime": 1785960000, "place": {"name": "Test Venue"}, "slug": "a"},
            {"title": "Winter Show (EST)", "start_datetime": 1794772800, "place": {"name": "Test Venue"}, "slug": "b"},
        ]
    )
    edt_events = philly_ask_a_punk_parser.parse(raw, datetime.date(2026, 8, 1), datetime.date(2026, 8, 9))
    assert len(edt_events) == 1
    assert edt_events[0]["date"] == "2026-08-05"
    assert edt_events[0]["time"] == "4:00 PM"  # 20:00 UTC - 4h (EDT)

    est_events = philly_ask_a_punk_parser.parse(raw, datetime.date(2026, 11, 10), datetime.date(2026, 11, 20))
    assert len(est_events) == 1
    assert est_events[0]["date"] == "2026-11-15"
    assert est_events[0]["time"] == "3:00 PM"  # 20:00 UTC - 5h (EST) -- was 4:00 PM under the old hardcoded offset


def test_philly_ask_a_punk_live_capture_2026_12_25() -> None:
    """The whole live /api/events response on 2026-12-25: every upcoming event
    the instance had. Three fall in New Year's week, including a multidate
    fest; none in the week of 2026-12-21."""
    raw = _read("philly-ask-a-punk-2026-12-25.json")
    events = philly_ask_a_punk_parser.parse(raw, datetime.date(2026, 12, 28), datetime.date(2027, 1, 3))
    assert [(e["date"], e["time"]) for e in events] == [
        ("2026-12-31", "6:00 PM"), ("2026-12-31", "7:00 PM"), ("2027-01-02", "6:30 PM")
    ]
    assert events[0]["title"] == "MUTATED MESS - 3 Days of Punk, Peace & Parties"
    assert philly_ask_a_punk_parser.parse(raw, datetime.date(2026, 12, 21), datetime.date(2026, 12, 27)) == []
    assert len(philly_ask_a_punk_parser.parse(raw, datetime.date(2026, 12, 21), datetime.date(2027, 12, 31))) == 6


# ---------------------------------------------------------------------------
# luma (iCal, UTC DTSTART + EDT/EST offset)
# ---------------------------------------------------------------------------


def test_luma_filters_to_target_week() -> None:
    events = luma_parser.parse(_read("luma.ics"), WEEK_START, WEEK_END)
    assert len(events) == 2
    assert {e["date"] for e in events} == {"2026-07-22", "2026-07-23"}


def test_luma_unescapes_ical_commas_in_location() -> None:
    events = luma_parser.parse(_read("luma.ics"), WEEK_START, WEEK_END)
    happy_hour = next(e for e in events if "Happy Hour" in e["title"])
    assert happy_hour["venue"] == "Morgan's Pier, 221 N Columbus Blvd, Philadelphia, PA 19106, USA"
    assert r"\," not in happy_hour["venue"]


def test_luma_flags_url_only_location_as_online() -> None:
    events = luma_parser.parse(_read("luma.ics"), WEEK_START, WEEK_END)
    online_event = next(e for e in events if "Online-Only" in e["title"])
    assert online_event["venue"] == "(online / see description)"
    assert online_event["url"] == "https://luma.com/event/evt-online-only"


def test_luma_empty_calendar_returns_empty_list_not_an_error() -> None:
    # Zero VEVENTs is a valid iCal state (a genuinely quiet feed), unlike
    # zero container elements in an HTML parser -- must not raise.
    events = luma_parser.parse("BEGIN:VCALENDAR\nEND:VCALENDAR\n", WEEK_START, WEEK_END)
    assert events == []


def test_luma_uses_correct_offset_across_the_edt_est_transition() -> None:
    # Regression test for a real bug: this parser used to hardcode a -4h
    # (EDT) offset with no DST branch, silently an hour off from
    # 2026-11-01 (when DST ends) through the following March. 2026-08-05
    # (EDT, UTC-4) and 2026-11-15 (EST, UTC-5) both encode 8pm UTC in the
    # feed; a fixed -4h offset would report 2026-11-15 as 4:00 PM instead
    # of the correct 3:00 PM.
    ics = (
        "BEGIN:VCALENDAR\n"
        "BEGIN:VEVENT\n"
        "DTSTART:20260805T200000Z\n"
        "SUMMARY:Summer Show (EDT)\n"
        "LOCATION:Test Venue\n"
        "END:VEVENT\n"
        "BEGIN:VEVENT\n"
        "DTSTART:20261115T200000Z\n"
        "SUMMARY:Winter Show (EST)\n"
        "LOCATION:Test Venue\n"
        "END:VEVENT\n"
        "END:VCALENDAR\n"
    )
    edt_events = luma_parser.parse(ics, datetime.date(2026, 8, 1), datetime.date(2026, 8, 9))
    assert len(edt_events) == 1
    assert edt_events[0]["date"] == "2026-08-05"
    assert edt_events[0]["time"] == "4:00 PM"  # 20:00 UTC - 4h (EDT)

    est_events = luma_parser.parse(ics, datetime.date(2026, 11, 10), datetime.date(2026, 11, 20))
    assert len(est_events) == 1
    assert est_events[0]["date"] == "2026-11-15"
    assert est_events[0]["time"] == "3:00 PM"  # 20:00 UTC - 5h (EST) -- was 4:00 PM under the old hardcoded offset


def test_luma_raises_when_response_is_not_ical_at_all() -> None:
    with pytest.raises(ParseError):
        luma_parser.parse("<html><body>404 not found</body></html>", WEEK_START, WEEK_END)


# ---------------------------------------------------------------------------
# meetup (iCal, TZID=America/New_York DTSTART)
# ---------------------------------------------------------------------------


def test_meetup_filters_to_target_week() -> None:
    events = meetup_parser.parse(_read("meetup.ics"), WEEK_START, WEEK_END)
    assert len(events) == 2
    assert {e["date"] for e in events} == {"2026-07-21", "2026-07-23"}


def test_meetup_missing_location_is_not_claimed_to_be_online() -> None:
    # Meetup's feeds carry no LOCATION for any event, so empty means unknown.
    events = meetup_parser.parse(_read("meetup.ics"), WEEK_START, WEEK_END)
    shark = next(e for e in events if "SHARK" in e["title"])
    assert shark["venue"] == "(venue not listed)"


def test_meetup_url_location_is_online() -> None:
    ics = _read("meetup.ics").replace(
        "LOCATION:PhilaMOCA\\, 531 N 12th St\\, Philadelphia\\, PA 19123", "LOCATION:https://zoom.us/j/1"
    )
    events = meetup_parser.parse(ics, WEEK_START, WEEK_END)
    assert next(e for e in events if "Watch Party" in e["title"])["venue"] == "(online)"


def test_meetup_venue_from_event_page() -> None:
    html = _read("meetup_event_page.html")
    url = "https://www.meetup.com/code-coffee-philly/events/316048093/"
    assert meetup_parser.venue_from_event_page(html, url) == (
        "Turkish Brew, 1444 N 7th St, Philadelphia, PA 19122",
        "1444 N 7th St, Philadelphia, PA 19122",
    )
    assert meetup_parser.venue_from_event_page(html, "https://www.meetup.com/g/events/999/") == ("(online)", "")
    assert meetup_parser.venue_from_event_page(html, "https://www.meetup.com/g/events/1/") is None
    assert meetup_parser.venue_from_event_page("<html></html>", url) is None


def test_meetup_enrich_venues_fills_unknowns_and_reports_failures() -> None:
    page = _read("meetup_event_page.html")
    ok = "https://www.meetup.com/code-coffee-philly/events/316048093/"
    bad = "https://www.meetup.com/code-coffee-philly/events/5/"
    events = [
        {"venue": "(venue not listed)", "url": ok},
        {"venue": "(venue not listed)", "url": bad},
        {"venue": "PhilaMOCA", "url": "https://www.meetup.com/x/events/316048093/"},
    ]

    def fetch(url: str) -> str:
        if url == bad:
            raise OSError("boom")
        return page

    failed = meetup_parser.enrich_venues(events, fetch)
    assert events[0]["venue"] == "Turkish Brew, 1444 N 7th St, Philadelphia, PA 19122"
    assert events[0]["venue_address"] == "1444 N 7th St, Philadelphia, PA 19122"
    assert events[1]["venue"] == "(venue not listed)"
    assert events[2]["venue"] == "PhilaMOCA"
    assert failed == [f"{bad} (OSError)"]


def test_meetup_enrich_venues_stops_after_a_retry_after_over_the_cap() -> None:
    urls = [f"https://www.meetup.com/g/events/{n}/" for n in (1, 2, 3)]
    events = [{"venue": "(venue not listed)", "url": url} for url in urls]
    asked: list[str] = []

    def fetch(url: str) -> str:
        asked.append(url)
        raise RateLimitedError("wait 120")

    assert meetup_parser.enrich_venues(events, fetch) == [f"{urls[0]} (RateLimitedError)"]
    assert asked == [urls[0]]


def test_meetup_unescapes_ical_commas_in_location() -> None:
    events = meetup_parser.parse(_read("meetup.ics"), WEEK_START, WEEK_END)
    watch_party = next(e for e in events if "Watch Party" in e["title"])
    assert watch_party["venue"] == "PhilaMOCA, 531 N 12th St, Philadelphia, PA 19123"


def test_meetup_empty_calendar_returns_empty_list_not_an_error() -> None:
    # Several real Meetup groups genuinely have zero upcoming events (see
    # the "Empty ... keep" status notes in SKILL.md) -- must not raise.
    events = meetup_parser.parse("BEGIN:VCALENDAR\nEND:VCALENDAR\n", WEEK_START, WEEK_END)
    assert events == []


def test_meetup_raises_when_response_is_not_ical_at_all() -> None:
    with pytest.raises(ParseError):
        meetup_parser.parse("<html><body>404 not found</body></html>", WEEK_START, WEEK_END)


# ---------------------------------------------------------------------------
# do215 -- undocumented JSON API (do215.json fixture trimmed from a real
# 2026-07-29 fetch of https://do215.com/events/2026/8/5.json)
# ---------------------------------------------------------------------------

DO215_WEEK_START = datetime.date(2026, 8, 3)
DO215_WEEK_END = datetime.date(2026, 8, 9)


def test_do215_filters_to_target_week() -> None:
    events = do215_parser.parse(_read("do215.json"), DO215_WEEK_START, DO215_WEEK_END)
    # Fixture has 3 in-window events (one -- Happy Together -- is duplicated
    # to test dedup) plus an is_ongoing:true entry and a plain stale entry,
    # both out of window.
    assert len(events) == 3
    assert {e["title"] for e in events} == {
        "Drink Responsibly",
        "Happy Together 2026 Tour",
        "KALEO - Way Down We Go Tour",
    }


def test_do215_dedupes_by_event_id() -> None:
    # The fixture includes the same event (id 17489762) twice, as real day
    # pages do when a "featured" listing bleeds across multiple day URLs.
    events = do215_parser.parse(_read("do215.json"), DO215_WEEK_START, DO215_WEEK_END)
    titles = [e["title"] for e in events]
    assert titles.count("Happy Together 2026 Tour") == 1


def test_do215_drops_is_ongoing_events_even_when_in_window() -> None:
    # is_ongoing:true is do215's "every day"-style recurring flag. This
    # fixture's ongoing entry (Chinese Lantern Festival) is also out of
    # window by date -- confirm it's absent for the ongoing reason too, by
    # checking a window that *would* include its date.
    events = do215_parser.parse(_read("do215.json"), datetime.date(2026, 6, 1), datetime.date(2026, 6, 10))
    assert events == []


def test_do215_drops_stale_entries_outside_window_even_when_not_ongoing() -> None:
    # Board Game Night (id 17338941, dated 2026-05-13) is stale by date but
    # is_ongoing: false -- isolates pure date filtering from the is_ongoing
    # filter, using a window that genuinely excludes its date.
    events = do215_parser.parse(_read("do215.json"), datetime.date(2026, 5, 20), datetime.date(2026, 5, 26))
    assert events == []


def test_do215_uses_tz_adjusted_date_not_the_mis_offset_begin_time() -> None:
    events = do215_parser.parse(_read("do215.json"), DO215_WEEK_START, DO215_WEEK_END)
    happy_together = next(e for e in events if "Happy Together" in e["title"])
    # tz_adjusted_begin_date is 2026-08-05T19:00:00-04:00; begin_time (wrong
    # offset, -05:00) would shift this to 8pm if used instead.
    assert happy_together["date"] == "2026-08-05"
    assert happy_together["time"] == "7:00 PM"


def test_do215_formats_venue_with_city_and_state_when_present() -> None:
    events = do215_parser.parse(_read("do215.json"), DO215_WEEK_START, DO215_WEEK_END)
    happy_together = next(e for e in events if "Happy Together" in e["title"])
    assert happy_together["venue"] == "Lansdowne Theater, Lansdowne, PA"


def test_do215_omits_city_when_venue_has_none() -> None:
    events = do215_parser.parse(_read("do215.json"), DO215_WEEK_START, DO215_WEEK_END)
    drink_responsibly = next(e for e in events if e["title"] == "Drink Responsibly")
    assert drink_responsibly["venue"] == "Winston On The Water"


# do215 venue objects -- a separate fixture (do215-venue-objects.json) rather
# than extra entries in do215.json, so the count assertions above keep testing
# what they were written to test. Shapes are all real: venue 511812 is
# "Nikki Lopez", a real DIY venue whose name reads like a person's, 500714
# Cherry Street Pier's address is bare street, 514514 restates its own title,
# 502134 Spruce Street Harbor has address:null, 510458 has address:"".


def _venue_events() -> dict[str, dict]:
    events = do215_parser.parse(_read("do215-venue-objects.json"), DO215_WEEK_START, DO215_WEEK_END)
    return {e["title"]: e for e in events}


def test_do215_appends_address_to_venue_title_rather_than_replacing_it() -> None:
    """venue 511812 is titled "Nikki Lopez" -- reads like a person's name, but
    is a real DIY venue that's appeared as a plain venue name in this
    project's own real weekly reports since 2026-06-10. Preferring address
    over title would "fix" a name that was never broken by wrecking every
    other good one (Union Transfer, Johnny Brenda's, City Winery all carry
    addresses too), and no available signal separates an unusually-named real
    venue from an actually bad title. Appending is the only lossless move."""
    event = _venue_events()["Address already carries locality"]
    assert event["venue"] == "Nikki Lopez, 304 South St, Philadelphia, PA 19147"
    assert event["venue_address"] == "304 South St, Philadelphia, PA 19147"
    assert event["venue_id"] == "511812"


def test_do215_composes_locality_onto_a_bare_street_address() -> None:
    """Bare streets must not reach check_selection.py's
    check_outside_philadelphia(), which deliberately skips address-less picks
    to avoid guessing -- a bare street would become a false warning."""
    event = _venue_events()["Bare street address"]
    assert event["venue_address"] == "121 N Christopher Columbus Blvd, Philadelphia, PA 19106"
    assert event["venue"] == "Cherry Street Pier, 121 N Christopher Columbus Blvd, Philadelphia, PA 19106"


def test_do215_does_not_repeat_a_venue_name_that_is_also_its_address() -> None:
    event = _venue_events()["Address restates the title"]
    assert event["venue"] == "Upper Merion Township Building Park"


def test_do215_treats_null_and_blank_addresses_as_absent() -> None:
    """Both shapes occur: venue 502134 has address:null, 510458 has "". Each
    falls back to the old city/state display and emits no venue_address."""
    events = _venue_events()
    for title in ("Null address falls back to city and state", "Empty and padded address"):
        event = events[title]
        assert "venue_address" not in event, title
        assert event["venue"].endswith(", Philadelphia, PA"), title


def test_do215_omits_venue_id_when_the_object_has_none() -> None:
    assert "venue_id" not in _venue_events()["Venue object has no id at all"]


def test_do215_marks_free_events_explicitly() -> None:
    events = do215_parser.parse(_read("do215.json"), DO215_WEEK_START, DO215_WEEK_END)
    drink_responsibly = next(e for e in events if e["title"] == "Drink Responsibly")
    assert drink_responsibly["cost"] == "Free"


def test_do215_builds_full_url_from_permalink() -> None:
    events = do215_parser.parse(_read("do215.json"), DO215_WEEK_START, DO215_WEEK_END)
    happy_together = next(e for e in events if "Happy Together" in e["title"])
    assert happy_together["url"] == "https://do215.com/events/2026/8/5/happy-together-2026-tour-tickets"


def test_do215_raises_when_events_key_missing() -> None:
    with pytest.raises(ParseError):
        do215_parser.parse(json.dumps({"paging": {}}), DO215_WEEK_START, DO215_WEEK_END)


def test_do215_raises_on_invalid_json() -> None:
    with pytest.raises(ParseError):
        do215_parser.parse("not json at all", DO215_WEEK_START, DO215_WEEK_END)


def test_do215_empty_events_list_is_not_an_error() -> None:
    # A day genuinely having nothing scheduled is a normal, valid result --
    # distinct from the API shape itself being broken (tested above).
    events = do215_parser.parse(json.dumps({"events": []}), DO215_WEEK_START, DO215_WEEK_END)
    assert events == []


# ---------------------------------------------------------------------------
# wxpn -- WXPN's Tribe Events API on xpn.org (wxpn.json fixture trimmed from a
# real 2026-10-18 fetch of xpn.org/wp-json/tribe/events/v1/events)
# ---------------------------------------------------------------------------

WXPN_WEEK_START = datetime.date(2026, 10, 19)
WXPN_WEEK_END = datetime.date(2026, 10, 25)


def test_wxpn_filters_to_target_week() -> None:
    events = wxpn_parser.parse(_read("wxpn.json"), WXPN_WEEK_START, WXPN_WEEK_END)
    # Fixture: 5 in-window, 1 out-of-window (Samantha Fish, Nov), 1 malformed
    # (no start_date).
    assert len(events) == 5
    assert "Samantha Fish" not in {e["title"] for e in events}
    assert "Malformed Entry, No Date" not in {e["title"] for e in events}


def test_wxpn_unescapes_html_entities() -> None:
    events = wxpn_parser.parse(_read("wxpn.json"), WXPN_WEEK_START, WXPN_WEEK_END)
    assert next(e for e in events if "Tom" in e["title"])["title"] == "Tom & Jerry / The Cats"
    assert next(e for e in events if "Sweet Gloom" in e["title"])["venue"] == "Ortlieb\u2019s"


def test_wxpn_all_day_events_have_blank_time_not_a_fake_midnight() -> None:
    events = wxpn_parser.parse(_read("wxpn.json"), WXPN_WEEK_START, WXPN_WEEK_END)
    mike_d = next(e for e in events if "Mike D" in e["title"])
    assert mike_d["time"] == ""
    assert mike_d["date"] == "2026-10-19"


def test_wxpn_timed_events_carry_their_start_time() -> None:
    events = wxpn_parser.parse(_read("wxpn.json"), WXPN_WEEK_START, WXPN_WEEK_END)
    assert next(e for e in events if "SAM AND LOUISE" in e["title"])["time"] == "12:00 PM"
    assert next(e for e in events if e["title"] == "The Maks")["time"] == "8:00 AM"


def test_wxpn_venue_is_blank_when_the_event_has_none() -> None:
    # The API sends an empty array, not an object, for an event with no venue.
    events = wxpn_parser.parse(_read("wxpn.json"), WXPN_WEEK_START, WXPN_WEEK_END)
    assert next(e for e in events if "Tom" in e["title"])["venue"] == ""


def test_wxpn_skips_entries_with_no_start_date() -> None:
    events = wxpn_parser.parse(_read("wxpn.json"), WXPN_WEEK_START, WXPN_WEEK_END)
    assert all(e["title"] != "Malformed Entry, No Date" for e in events)


def test_wxpn_url_falls_back_to_unescaped_website_when_xpn_url_missing() -> None:
    events = wxpn_parser.parse(_read("wxpn.json"), WXPN_WEEK_START, WXPN_WEEK_END)
    tom = next(e for e in events if "Tom" in e["title"])
    assert tom["url"] == "https://tickets.example.com/e?a=1&b=2"
    assert tom["cost"] == "$20"


def test_wxpn_description_carries_categories_minus_the_noise_one() -> None:
    events = wxpn_parser.parse(_read("wxpn.json"), WXPN_WEEK_START, WXPN_WEEK_END)
    assert next(e for e in events if "Mike D" in e["title"])["description"] == "WXPN Welcomes"
    assert next(e for e in events if "SAM AND LOUISE" in e["title"])["description"] == "Free At Noon, WXPN Welcomes"
    assert next(e for e in events if "Sweet Gloom" in e["title"])["description"] == ""


def test_wxpn_raises_when_response_is_not_a_list() -> None:
    with pytest.raises(ParseError):
        wxpn_parser.parse(json.dumps({"error": "not found"}), WXPN_WEEK_START, WXPN_WEEK_END)


def test_wxpn_raises_on_invalid_json() -> None:
    with pytest.raises(ParseError):
        wxpn_parser.parse("not json", WXPN_WEEK_START, WXPN_WEEK_END)


def test_wxpn_empty_list_is_not_an_error() -> None:
    events = wxpn_parser.parse("[]", WXPN_WEEK_START, WXPN_WEEK_END)
    assert events == []


# ---------------------------------------------------------------------------
# cinespeak -- server-rendered WordPress blocks (cinespeak.html fixture
# trimmed from a real 2026-07-29 fetch of cinespeak.org/cinema/)
# ---------------------------------------------------------------------------

CINESPEAK_WEEK_START = datetime.date(2026, 8, 3)
CINESPEAK_WEEK_END = datetime.date(2026, 8, 9)


def test_cinespeak_live_capture_2026_12_25() -> None:
    """The live event list on 2026-12-25 (trimmed): seven screenings, the first
    on 2027-01-12, so New Year's week is genuinely empty, not a parse miss."""
    html = _read("cinespeak-2026-12-25.html")
    assert cinespeak_parser.parse(html, datetime.date(2026, 12, 28), datetime.date(2027, 1, 3)) == []
    events = cinespeak_parser.parse(html, datetime.date(2026, 12, 21), datetime.date(2027, 12, 31))
    assert len(events) == 7
    assert (events[0]["date"], events[0]["time"]) == ("2027-01-12", "7:00 PM")
    assert events[0]["title"] == "A City in the Forest *Philadelphia Premiere*"
    assert events[0]["venue"]


def test_cinespeak_filters_to_target_week() -> None:
    events = cinespeak_parser.parse(_read("cinespeak.html"), CINESPEAK_WEEK_START, CINESPEAK_WEEK_END)
    # Fixture has 4 events total; only Crooklyn (Aug 3) is in the target week.
    assert len(events) == 1
    assert events[0]["title"] == "Crooklyn (1994)"


def test_cinespeak_parses_venue_from_maps_link_not_ticket_link() -> None:
    events = cinespeak_parser.parse(_read("cinespeak.html"), CINESPEAK_WEEK_START, CINESPEAK_WEEK_END)
    assert events[0]["venue"] == "Two Locals Brewing"
    assert events[0]["url"] == "https://cinespeak.eventive.org/schedule/6a16f9b8b94123950ecaa48d"


def test_cinespeak_handles_irregular_whitespace_in_date_string() -> None:
    # Real markup: "August 3, 2026   @ 7:00  pm" -- multiple spaces around "@".
    events = cinespeak_parser.parse(_read("cinespeak.html"), CINESPEAK_WEEK_START, CINESPEAK_WEEK_END)
    assert events[0]["date"] == "2026-08-03"
    assert events[0]["time"] == "7:00 PM"


def test_cinespeak_description_carries_the_tag_when_present() -> None:
    events = cinespeak_parser.parse(_read("cinespeak.html"), CINESPEAK_WEEK_START, CINESPEAK_WEEK_END)
    assert events[0]["description"] == "Short Narrative"


def test_cinespeak_handles_missing_tag_gracefully() -> None:
    # "Elio" (Aug 14, outside this test's window but confirms no crash) has no
    # .wp-block-post-terms element at all -- widen the window to include it.
    events = cinespeak_parser.parse(_read("cinespeak.html"), datetime.date(2026, 8, 10), datetime.date(2026, 8, 16))
    elio = next(e for e in events if "Elio" in e["title"])
    assert elio["description"] == ""


def test_cinespeak_preserves_sold_out_marker_in_title() -> None:
    events = cinespeak_parser.parse(_read("cinespeak.html"), datetime.date(2026, 8, 17), datetime.date(2026, 8, 23))
    assert any("*SOLD OUT*" in e["title"] for e in events)


def test_cinespeak_raises_on_structural_mismatch() -> None:
    with pytest.raises(ParseError):
        cinespeak_parser.parse("<html><body>nothing here</body></html>", CINESPEAK_WEEK_START, CINESPEAK_WEEK_END)


# ---------------------------------------------------------------------------
# lightbox-film-center -- two-stage source (lightbox-index.html: a real
# 2026-07-29 fetch of the homepage, trimmed to 3 of 6 real cards;
# lightbox.json: the collector-merged candidate+detail_html shape parse()
# actually consumes, built from real detail-page JSON-LD for the same 3
# events plus 2 synthetic failure-mode entries)
# ---------------------------------------------------------------------------

LIGHTBOX_WEEK_START = datetime.date(2026, 7, 27)
LIGHTBOX_WEEK_END = datetime.date(2026, 8, 2)


def test_lightbox_parse_index_extracts_title_and_href() -> None:
    candidates = lightbox_parser.parse_index(_read("lightbox-index.html"))
    assert len(candidates) == 3
    assert candidates[0] == {
        "title": "O'er the Land & Bestiary",
        "href": "https://www.lightboxfilmcenter.org/events/oer-the-land-bestiary",
    }


def test_lightbox_parse_index_raises_on_structural_mismatch() -> None:
    with pytest.raises(ParseError):
        lightbox_parser.parse_index("<html><body>nothing here</body></html>")


def test_lightbox_filters_to_target_week_using_detail_page_jsonld() -> None:
    events = lightbox_parser.parse(_read("lightbox.json"), LIGHTBOX_WEEK_START, LIGHTBOX_WEEK_END)
    # Fixture has 5 candidates: 2 in-window (real JSON-LD), 1 out-of-window
    # (Mikey and Nicky, Sep 9), 1 with a failed detail fetch (detail_html:
    # null), 1 with a detail page that has no JSON-LD Event block at all.
    assert len(events) == 2
    assert {e["title"] for e in events} == {"O'er the Land & Bestiary", "Physical Media Fair"}


def test_lightbox_uses_authoritative_year_from_detail_jsonld() -> None:
    # The homepage index never carries a year at all ("Wed, Jul 29") -- this
    # confirms the parser gets the year from the detail page's startDate,
    # not by inferring it from the year-less index text.
    events = lightbox_parser.parse(_read("lightbox.json"), LIGHTBOX_WEEK_START, LIGHTBOX_WEEK_END)
    oer = next(e for e in events if "Bestiary" in e["title"])
    assert oer["date"] == "2026-07-29"
    assert oer["time"] == "7:00 PM"


def test_lightbox_venue_combines_name_and_address() -> None:
    events = lightbox_parser.parse(_read("lightbox.json"), LIGHTBOX_WEEK_START, LIGHTBOX_WEEK_END)
    oer = next(e for e in events if "Bestiary" in e["title"])
    assert oer["venue"] == "Moore College of Art & Design, 1916 Race St, Philadelphia, PA 19103, USA"


def test_lightbox_unescapes_html_entities_from_the_templated_jsonld() -> None:
    events = lightbox_parser.parse(_read("lightbox.json"), LIGHTBOX_WEEK_START, LIGHTBOX_WEEK_END)
    oer = next(e for e in events if "Bestiary" in e["title"])
    assert oer["title"] == "O'er the Land & Bestiary"
    assert "&amp;" not in oer["title"]


def test_lightbox_skips_candidate_with_failed_detail_fetch() -> None:
    events = lightbox_parser.parse(_read("lightbox.json"), LIGHTBOX_WEEK_START, LIGHTBOX_WEEK_END)
    assert all(e["title"] != "Broken Detail Fetch" for e in events)


def test_lightbox_skips_candidate_with_no_jsonld_on_detail_page() -> None:
    # Wix returns 200 with its SPA shell even for a broken/unresolved detail
    # URL (confirmed live) -- this must be a skip, not a crash.
    events = lightbox_parser.parse(_read("lightbox.json"), LIGHTBOX_WEEK_START, LIGHTBOX_WEEK_END)
    assert all(e["title"] != "Detail Page With No JSON-LD" for e in events)


def test_lightbox_raises_on_invalid_top_level_json() -> None:
    with pytest.raises(ParseError):
        lightbox_parser.parse("not json", LIGHTBOX_WEEK_START, LIGHTBOX_WEEK_END)


def test_lightbox_raises_when_not_a_list() -> None:
    with pytest.raises(ParseError):
        lightbox_parser.parse(json.dumps({"not": "a list"}), LIGHTBOX_WEEK_START, LIGHTBOX_WEEK_END)


def test_lightbox_empty_candidate_list_is_not_an_error() -> None:
    events = lightbox_parser.parse("[]", LIGHTBOX_WEEK_START, LIGHTBOX_WEEK_END)
    assert events == []


# ---------------------------------------------------------------------------
# philadelphia-film-society -- rendered Fandango showtime text, merged
# per-venue-per-day by the collector (philadelphia-film-society.json
# fixture: real film/showtime data captured live 2026-08-01 from all 3
# venues, reassembled into 2 sample days each, plus one failed-fetch entry,
# one genuinely-dark-day entry, and one out-of-window entry)
# ---------------------------------------------------------------------------

PFS_WEEK_START = datetime.date(2026, 8, 3)
PFS_WEEK_END = datetime.date(2026, 8, 9)


def test_pfs_filters_to_target_week_and_extracts_all_venues() -> None:
    events = philadelphia_film_society_parser.parse(
        _read("philadelphia-film-society.json"), PFS_WEEK_START, PFS_WEEK_END
    )
    # 2 (center/wed) + 1 (center/sat) + 1 (bourse/wed) + 0 (bourse/sat, failed)
    # + 1 (east/wed) + 0 (east/sat, dark) + 0 (out-of-window) = 5
    assert len(events) == 5
    titles = {e["title"] for e in events}
    assert titles == {
        "Compensation",
        "The Odyssey (2026)",
        "Vanishing Point",
        "Sheep in the Box (2026)",
        "The Outlaw Josey Wales",
    }


def test_pfs_joins_multiple_showtimes_for_one_film() -> None:
    events = philadelphia_film_society_parser.parse(
        _read("philadelphia-film-society.json"), PFS_WEEK_START, PFS_WEEK_END
    )
    odyssey = next(e for e in events if "Odyssey" in e["title"])
    assert odyssey["time"] == "12:00 PM, 3:30 PM, 7:30 PM"
    assert odyssey["date"] == "2026-08-05"


def test_pfs_venue_combines_collector_provided_name_and_address() -> None:
    events = philadelphia_film_society_parser.parse(
        _read("philadelphia-film-society.json"), PFS_WEEK_START, PFS_WEEK_END
    )
    compensation = next(e for e in events if e["title"] == "Compensation")
    assert compensation["venue"] == "PFS Film Society Center, 1412 Chestnut Street, Philadelphia, PA 19102"
    assert compensation["url"] == "https://www.fandango.com/pfs-film-society-center-aaxow/theater-page"


def test_pfs_description_carries_rating_and_runtime() -> None:
    events = philadelphia_film_society_parser.parse(
        _read("philadelphia-film-society.json"), PFS_WEEK_START, PFS_WEEK_END
    )
    compensation = next(e for e in events if e["title"] == "Compensation")
    assert compensation["description"] == "Rated Not Rated. Runtime: 1 hr 31 min."


def test_pfs_skips_entry_with_failed_fetch() -> None:
    events = philadelphia_film_society_parser.parse(
        _read("philadelphia-film-society.json"), PFS_WEEK_START, PFS_WEEK_END
    )
    assert all("Sheep in the Box" != e["title"] or e["date"] != "2026-08-08" for e in events)


def test_pfs_genuinely_dark_day_is_not_an_error() -> None:
    # East Theater's Saturday entry has real rendered_text (the venue header
    # is there) but zero "Rated:" blocks -- a dark day, not a broken fetch.
    events = philadelphia_film_society_parser.parse(
        _read("philadelphia-film-society.json"), PFS_WEEK_START, PFS_WEEK_END
    )
    assert all(e["venue"] != "PFS East Theater, 125 S. 2nd Street, Philadelphia, PA 19106" or e["date"] != "2026-08-08" for e in events)


def test_pfs_raises_on_invalid_json() -> None:
    with pytest.raises(ParseError):
        philadelphia_film_society_parser.parse("not json", PFS_WEEK_START, PFS_WEEK_END)


def test_pfs_raises_when_not_a_list() -> None:
    with pytest.raises(ParseError):
        philadelphia_film_society_parser.parse(json.dumps({"not": "a list"}), PFS_WEEK_START, PFS_WEEK_END)


def test_pfs_empty_entry_list_is_not_an_error() -> None:
    events = philadelphia_film_society_parser.parse("[]", PFS_WEEK_START, PFS_WEEK_END)
    assert events == []


# ---------------------------------------------------------------------------
# gcal -- Google Calendar API event resources (gcal.json fixture mirrors the
# real API shape for the 3 venue calendars, including both start variants)
# ---------------------------------------------------------------------------

GCAL_WEEK_START = datetime.date(2026, 8, 3)
GCAL_WEEK_END = datetime.date(2026, 8, 9)


def test_gcal_every_event_has_a_nonempty_url() -> None:
    """THE regression guard for this module's reason to exist.

    On 2026-08-01 an improvised one-off conversion script wrote all 15 events
    across the three calendars with `"url": ""` -- silently, since counts and
    every other field were right. Nothing in the pipeline noticed.
    """
    events = gcal_parser.parse(_read("gcal.json"), GCAL_WEEK_START, GCAL_WEEK_END)
    assert events, "fixture should yield events"
    assert all(e["url"] for e in events), [e for e in events if not e["url"]]


def test_gcal_filters_to_target_week_and_skips_cancelled_and_malformed() -> None:
    events = gcal_parser.parse(_read("gcal.json"), GCAL_WEEK_START, GCAL_WEEK_END)
    titles = {e["title"] for e in events}
    assert titles == {
        "☕️ Coffee Talk",
        "Super Troopers 3 (2026)",
        "Event With No Location Field",
        "Event With No htmlLink",
    }
    assert "Cancelled Event" not in titles
    assert "Way Out Of Window" not in titles
    assert "Malformed Start" not in titles


def test_gcal_parses_timed_events_with_local_time() -> None:
    events = gcal_parser.parse(_read("gcal.json"), GCAL_WEEK_START, GCAL_WEEK_END)
    coffee = next(e for e in events if "Coffee Talk" in e["title"])
    assert coffee["date"] == "2026-08-03"
    assert coffee["time"] == "6:00 PM"
    assert coffee["url"] == "https://www.google.com/calendar/event?eid=evt-timed-inweek"


def test_gcal_all_day_event_gets_blank_time_not_fake_midnight() -> None:
    events = gcal_parser.parse(_read("gcal.json"), GCAL_WEEK_START, GCAL_WEEK_END)
    film = next(e for e in events if "Super Troopers" in e["title"])
    assert film["date"] == "2026-08-07"
    assert film["time"] == ""


def test_gcal_falls_back_to_calendar_venue_when_event_has_no_location() -> None:
    events = gcal_parser.parse(_read("gcal.json"), GCAL_WEEK_START, GCAL_WEEK_END)
    no_loc = next(e for e in events if e["title"] == "Event With No Location Field")
    assert no_loc["venue"] == "Iffy Books, 404 S. 20th St., Philadelphia, PA 19146"


def test_gcal_falls_back_to_calendar_url_when_event_has_no_htmllink() -> None:
    events = gcal_parser.parse(_read("gcal.json"), GCAL_WEEK_START, GCAL_WEEK_END)
    no_link = next(e for e in events if e["title"] == "Event With No htmlLink")
    assert no_link["url"] == "https://iffybooks.net/"


def test_gcal_raises_when_items_key_missing() -> None:
    with pytest.raises(ParseError):
        gcal_parser.parse(json.dumps({"venue": "x"}), GCAL_WEEK_START, GCAL_WEEK_END)


def test_gcal_raises_on_invalid_json() -> None:
    with pytest.raises(ParseError):
        gcal_parser.parse("not json", GCAL_WEEK_START, GCAL_WEEK_END)


def test_gcal_empty_items_is_not_an_error() -> None:
    events = gcal_parser.parse(json.dumps({"items": []}), GCAL_WEEK_START, GCAL_WEEK_END)
    assert events == []
