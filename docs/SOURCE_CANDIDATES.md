# Source candidates: Philadelphia events Do215 misses

> **Research only (2026-12-25).** Nothing here is wired into Collection. No parser, collector or
> `expected_yield.json` change was made. Every response quoted below was fetched once or twice on
> 2026-12-25 and worked on offline from the saved copy.

Do215 supplies most of what Collection gathers: 267 to 820 events a week in the committed
`data/*/do215.json` files, against single digits for most other sources. This doc looks for
sources that add events Greg would pick
(`.claude/skills/personal-interests`, `event-selection-philosophy`) and that Do215 does **not**
already carry.

## Found along the way: Do215 January URLs redirect (affects the 2026-12-27 run)

`collectDo215` (`src/collectSource.ts`) builds `https://do215.com/events/${year}/${month}/${day}/__data.json`
with an **unpadded** month. For January the site no longer serves that path. It answers
`/events/2027/1/1/__data.json` with HTTP 200 and the body
`{"type":"redirect","location":"/events/2027/01/1"}`. `decodeDayPage` then throws "response isn't a
SvelteKit data payload". The zero-padded `/events/2027/01/1/__data.json` works. The day is not padded.

- **Sunday 2026-12-27's run** covers 12-28..01-03. Jan 1–3 would be recorded as failed requests,
  and Do215 would still report `ok`.
- **The run after that** (01-04..01-10) would fail every day, so the source fails outright.
- `scripts/collect_source.py` (the rollback path) also uses an unpadded month, on the old `.json`
  endpoint. That endpoint was not tested here.
- The TS collector has only ever run in two-digit months (Oct–Dec), and the tests use only `2026/10/...` URLs.

This doc does not fix it. It is flagged for the collector threads.

## How overlap was measured

- **Target week (2026-12-28..2027-01-03).** I fetched Do215's day pages the way
  `collectDo215` does, with 12 requests in total:
  - page 1 of all seven days;
  - the three unpadded January URLs that returned the redirect above;
  - pages 2–3 of Dec 29.

  That is 161 of roughly 490 listed events. Only Dec 29 is fully paged. The one candidate event that
  falls in the target week (Philly DSA, Dec 29) is on that day, so its "0 of 1" is a complete check.
- **History.** I also matched each candidate's own past listings against the committed full Do215
  weeks, 2026-08-03..2026-12-27. Those weeks are complete pagination from production runs.
- **Matching rule.** Two events match when they fall on the same date and their normalized titles
  overlap by at least 0.6. Titles are normalized by lowercasing, folding accents, dropping
  `[SOLD OUT]`-style brackets and stopwords, then comparing as token sets. The overlap is
  |A∩B| / min(|A|,|B|). I spot-checked the hits. A few are loose: DSA's
  "Electoral Committee Potluck" matched Do215's "Electoral Committee Meeting" on the same day. Treat
  the history figures as ±2.
- **Week of 2026-12-28.** It is a holiday week, so most candidates list nothing in it (0 of 0).
  Each section therefore also gives the nearest week the source does list.

## Summary

| # | Candidate | Interest fit | Feed | Target week: on Do215 | History: on Do215 | Volume | Parser effort |
|---|---|---|---|---|---|---|---|
| 1 | **Kelly Writers House** (Penn) | Literature (Core); readings, poetry, free | Static PHP month page | 0 of 0 (winter break) | **0 of 20** (Nov–Dec) | ~15/month in term, 0 over breaks | New small HTML parser, Rotunda-style month context |
| 2 | **A Novel Idea on Passyunk** | Literature, horror/occult book clubs, indie bookstore; walkable from Point Breeze | Public Google Calendar | 0 of 0 | **6 of 64** (Aug–Dec) | ~3/week, plus noise | **Config only** (`GCAL_CALENDARS` entry), plus a title filter |
| 3 | **Bowerbird** | Experimental music; synth-building workshops (DIY electronics × music) | WP Tribe Events REST API | 0 of 0 | **0 of 8** (Dec) | ~8/month | Existing shape (WXPN's Tribe collector) |
| 4 | **Scribe Video Center** | Film × politics (community/Black-history documentary) | Drupal 10, server-rendered list | 0 of 0 | ~3 Do215 listings in 5 months; see section | ~2–5/month, Fridays | New small HTML parser |
| 5 | **Philly DSA** | Leftist politics (Core): program/night school, reading groups, solidarity cinema | Public Google Calendar (fed from Action Network) | **0 of 1** | **78 of 179** (44%) | ~9/week, mostly internal meetings | **Config only** (`GCAL_CALENDARS` entry) |

The ranking reflects how much each source adds after overlap, weighted by interest fit, then by
parser cost.

- **#1 and #2** add the most new, pickable Core events.
- **#3 is cheap**, but part of what it covers already arrives: Bowerbird's shows at The Rotunda come in
  through `the-rotunda.json`. 2026-11-30's "Water Can Assume Any Form" was a Top 3 pick that way. What it
  adds is its AMLA workshops and its non-Rotunda concerts.
- **#5 is about half covered** by Do215 already, and most of what is left is committee meetings. It is
  worth adding only because it is free to add.

### Recommended route for the two Google Calendars

Use a `GCAL_CALENDARS` entry (`src/collectSource.ts`, mirrored in Python), the same route Iffy Books
and Wooden Shoe already take. Don't fetch the public `basic.ics`.

- The repo's iCal reader (`src/eventParsers/ical.ts`, used by `luma`/`meetup`) does not expand `RRULE`.
- DSA's ICS has 12 recurring series and A Novel Idea's has 52. One of them, ANI's "Adult Fiction Book
  Club", repeats monthly with no end date. The ICS route would drop those occurrences silently.
- The Calendar API call in `gcalCollector` passes `singleEvents: true`, so Google expands them. The
  existing OAuth refresh-token auth (`getCalendarService`) can read any public calendar, and no
  parser code is needed.

The ICS files are 1.0 MB (DSA) and 1.86 MB (ANI). Both are under the TS fetch cap
(`MAX_BODY_BYTES` = 5 MB), but the API route avoids pulling years of history every week.

---

## 1. Kelly Writers House (University of Pennsylvania)

`https://writing.upenn.edu/wh/calendar/` redirects to the current month, `MMYY.php` (for example
`1226.php` is December 2026).

**Fit.** Readings, poetry, author conversations, nearly all free, in University City (no access note
needed). November 2026 had Mark Nowak (a worker-poet, so literature × labour politics), Sam Sax, and
Charles Bernstein. This is the "bookstore reading / easy to miss" profile from Prioritize #1.

**Target week.** Nothing: Penn is on winter break. As of 12-25 `0127.php` has the January day headings
but no events yet. Spring programming appears about when term starts.

**Nearest week with events, 2026-11-16..22** (`1126.php`):

| Date | Title | Venue |
|---|---|---|
| 11-17 | Mallary Tenore Tarpley, author of *SLIP*: a conversation | Kelly Writers House |
| 11-17 | The Poetic Record: Chris Mustazza with Charles Bernstein | Kelly Writers House |
| 11-18 | The Re-Declaration Project: a presentation by Johanna Drucker | Kelly Writers House |
| 11-19 | Sacred Houses: Lorene Cary and Duncan Faherty with Simone White | Kelly Writers House |

**Overlap.** 0 of 0 in the target week. In history, **0 of 20** November–December events are on
Do215. The only Do215 event in six months that mentions "Writers House" is unrelated, at Tattooed Mom.

**Stability.**
- **Feed type:** plain server-rendered HTML. Each day is an `<h2 id="D">`, each event an `<h3>` title
  plus an `<h4>` time-and-room line, and a `<p class="description">`.
- **JS/browser:** not needed.
- **Auth/rate limits:** none seen. It is a static page on Penn's servers.
- **Churn:** the Wayback Machine has captures of `/wh/calendar/` every year from 2006 to 2026, always
  301/302 to a month page. This is the same URL scheme for 20 years.
- **Official or scraped:** official, but a scrape. There is no feed.

**Parser effort.** Small new parser. The month comes from the URL, not the page, so it needs month
context exactly like `the-rotunda`: fetch both months when a week spans two, then merge. One quirk:
the `<h3>`/`<h4>` roles vary. Sometimes `<h3>` is the speaker and `<h4>` the series ("A reading by
Mark Nowak" / "But Company Reading Series"), and the time then sits in a later line. Some entries are
internal (planning committee, internship info session) and would need light filtering, or can be left
to Selection.

## 2. A Novel Idea on Passyunk

The store's Events page (`https://www.anovelideaphilly.com/pages/events`, Shopify) embeds the public
Google Calendar `anovelideaphilly@gmail.com`.

**Fit.** An independent bookstore at 1726 E Passyunk Ave, within walking distance of Point Breeze. It
runs readings and launches, a monthly *Myth & Legend* book club (horror and folklore titles), a fiction
book club, tarot and astrology workshops (occult), and offsite readings ("Readings from Exhibit G:
Poems, Essays, and Photographs of Gaza"). The store claims 1,300+ events in eight years.

**Target week.** No single events. The 12-24 hours entry is the last one before January.

**Nearest weeks:**

| Date | Title | Venue |
|---|---|---|
| 2026-12-10 | Myth & Legend Book Club: *This Princess Kills Monsters* | A Novel Idea on Passyunk |
| 2026-12-13 | Astrology Readings with Cyanna | A Novel Idea on Passyunk |
| 2027-01-10 | Creating A Year-Ahead Spread Workshop | A Novel Idea on Passyunk |
| 2027-01-14 | Myth & Legend Book Club: *Chateau Reverie* | A Novel Idea on Passyunk |
| 2027-01-22 | Planets and Psyche: Archetypal Astrology Workshop | A Novel Idea on Passyunk |
| 2027-01-23 | *Hemlock* Paperback Release Party | A Novel Idea on Passyunk |

**Overlap.** 0 of 0 in the target week. In history, **6 of 64** (Aug–Dec) are on Do215. Two of those are
the BID's Passeggiata and one is "Harvest Jawn" at the co-op, so they are not really the store's own
events. Do215 had one store event in six months, the 8th Anniversary Party.

**Noise.** The calendar mixes in store-hours entries ("Holiday Hours 12-7", "Shop Open 2-6"), private
bookings ("Date Night … BOOKED", "Private Book Club"), and the store's tabling at other people's fairs.
That is about 25 of the 64. A title filter would be the only code: `Hours`, `Shop Open`, `BOOKED`,
`Private`.

**Stability.**
- **Feed type:** Google Calendar.
- **JS/browser:** not needed.
- **Auth/rate limits:** Calendar API auth already exists for Iffy Books and Wooden Shoe.
- **Churn:** none to have. The Wayback Machine has no captures of the Shopify events page, but the
  calendar is the stable part.
- **Official or scraped:** the store's own calendar.
- **Risk:** a personal Gmail calendar could be made private without notice. That would fail loudly
  (API 404), not silently.

**Parser effort.** A config entry in `GCAL_CALENDARS`, plus the title filter above.

## 3. Bowerbird

`https://bowerbird.org/wp-json/tribe/events/v1/events?start_date=…&end_date=…`

**Fit.**
- Experimental and new-music concerts.
- A synth-building and synthesis workshop series at AMLA Studios at Esperanza: "Intro to Synth
  Building: Make Your Own Light Theremin", "From Fania to Buchla". That is DIY electronics (Strong)
  crossed with music.
- An all-free "Winter Dronestice".
- Selection has already picked a Bowerbird show once, when it arrived via the Rotunda.

**Target week.** Nothing.

**Nearest week with events, 2026-12-07..13:**

| Date | Title | Venue |
|---|---|---|
| 12-08 | Exploring Filtering | AMLA Studios at Esperanza |
| 12-10 | Intro to Synth Building: Make Your Own Light Theremin | AMLA Studios at Esperanza |
| 12-12 | GLASS BODY. PHANTOM HORSE. | University Lutheran |

The next upcoming event is 2027-01-15, "Hologram" at University Lutheran.

**Overlap.** 0 of 0 in the target week. In history, **0 of 8** (December) are on Do215. Against what
Collection already gathers, 1 of 8 ("Water Can Assume Any Form", 12-04) arrived through
`the-rotunda.json`. Do215 lists Bowerbird only when the show is at the Rotunda: 2 events in six months.

**Stability.**
- **Feed type:** official WordPress Tribe Events REST API, which filters by date on the server.
- **JS/browser:** not needed.
- **Auth/rate limits:** none seen. Two requests.
- **Churn:** the Wayback Machine has `/events/` live (200) every year from 2018 to 2026.
- **Official or scraped:** official API.

**Parser effort.** An existing shape. WXPN's collector (`collectWxpn`/`wxpn.ts`) already reads this
exact API with pagination. The new work is a second instance with Bowerbird's URL, plus venue mapping
(AMLA is in Hunting Park, so it needs an access note).

**Caveat.** AMLA Studios at Esperanza is in North Philadelphia, far from Point Breeze, so every pick
there needs an access note.

## 4. Scribe Video Center

`https://scribe.org/screenings` (Drupal 10). There is also `/calendar`, a 3.9 MB Drupal calendar view
that is not worth using.

**Fit.**
- Community and independent documentary screenings with a political and Black-history line:
  Producers' Forum, Storyville, Street Movies. Film (Core) crossed with politics (Core).
- $4–8 or pay-as-you-wish.
- 3908 Lancaster Ave (Powelton/West Philly, by University City).

**Target week.** Nothing.

**Nearest listed screenings:**

| Date | Title | Venue |
|---|---|---|
| 2027-01-15 | Producers' Forum: *Mário* by Billy Woodberry | Scribe Video Center |
| 2027-01-29 | Producers' Forum: *A Good Eye: Capturing Joy* by Floyd Webb | Scribe Video Center |
| 2027-02-05 | Storyville: *The Story of Karen & Omar Askia Ali* (WIP) | Scribe Video Center |
| 2027-02-12 | Selections from North Philadelphia History Festival: The John Coltrane Edition | Scribe Video Center |

**Overlap.** 0 of 0 in the target week. History can't be measured directly: the page lists only
upcoming screenings, and every listed date is past the committed Do215 data. As an indirect figure,
Do215 carried exactly **3 Scribe events in 5 months** (2026-08-30 StreetMovies!, 09-05 "Community
Archives Through Art", 10-16 "Possession: Body, Memory, Home"). Scribe's own cadence is 2–5 screenings
a month, plus workshops, so Do215 sees a minority of them.

**Stability.**
- **Feed type:** server-rendered HTML. Each item is a title link, a `Friday, January 15, 2027 at 7:00 PM`
  line, a cost and a teaser. I found no iCal export.
- **JS/browser:** not needed.
- **Auth/rate limits:** none seen.
- **Churn:** the Wayback Machine has `/screenings` at 200 every year from 2017 to 2026. The 2025
  capture was a 301, probably the www→apex move.
- **Official or scraped:** official site, scraped.

**Parser effort.** Small new HTML parser. The date line is regular and carries a year, so it needs no
year inference.

## 5. Philly DSA

The `/events` page of phillydsa.org (Squarespace) embeds the public Google Calendar
`baed11tvm1nnnb3am8ihpafq7c@group.calendar.google.com`. That calendar's own description says it is
"automatically updated based on our Action Network events".

**Fit.** Leftist politics (Core):
- Program School and Night School;
- Marxist and *The Dispossessed* reading groups (Le Guin is a named anchor);
- Solidarity Cinema screenings;
- panels ("'A Predatory State' Report Panel with Noura Erakat").

Most of the volume is committee meetings, socials and canvasses, which are not Top 3 material. Some
events are in Chester County.

**Target week (complete check; Dec 29 fully paged on Do215):**

| Date | Title | Venue | On Do215? |
|---|---|---|---|
| 12-29 7:00 PM | Program School: Workers Deserve More | Zoom (RSVP for link) | no |

That makes **0 of 1**.

**Next week with events, 2027-01-04..17 (selected):** Teach-in: Cuba (01-09, People's HQ, 924
Cherry St); Marxist Reading Group: *Women, Race, and Class* (01-13); Solidarity Cinema: *On Falling*
(01-16, PFS Center). There are also 9 meetings or canvasses.

**Overlap.** In history, **78 of 179** (44%, Aug–Dec) are on Do215. Do215 evidently ingests much of
Action Network already. Several of the pickable misses were: the Noura Erakat panel, "Socialist Night
School: Weaponizing Antisemitism", "Thirteen in Gaza: Solidarity Cinema" (at the Rotunda, so possibly
in `the-rotunda.json`), and a Name Change Clinic.

**Stability.**
- **Feed type:** the chapter's official Google Calendar, synced from Action Network.
- **JS/browser:** not needed.
- **Auth/rate limits:** the existing Calendar API auth.
- **Churn:** the Wayback Machine has `/events` at 200 every year from 2019 to 2026. The 2025 capture
  was a 301.
- **Official or scraped:** official.

**Parser effort.** A config entry in `GCAL_CALENDARS`. The volume (~9 a week, mostly internal) adds
Selection-input noise. A title filter (`Committee Meeting`, `Canvass`, `Phonebank`, `Chesco`) would
halve it, if wanted.

---

## Considered and rejected

| Source | Why not |
|---|---|
| Rosenbach Museum & Library (Squarespace `?format=json`) | Excellent feed and fit (Poe, *Carmilla*, Dracula), but **29 of 30** past events are already on Do215. |
| Mütter Museum (Gatsby `page-data.json`, Drupal-backed) | Good fit (macabre lectures, Not So Silent Cinema), but **23 of 29** already on Do215. Its timestamps are local time mislabeled `+00:00`. |
| Philadelphia Clef Club (Tribe API) | 2 events in Dec–Jan, both already on Do215 (16 Clef Club listings there). |
| Bartram's Garden (Tribe API) | 1 event in Dec–Jan, already on Do215. |
| Ars Nova Workshop (WP, OpenDate ticketing) | Strong jazz fit, but its shows are at Solar Myth, which Do215 lists (16 events Aug–Dec, including Flatlands, Linda Sikhakhane, Immanuel Wilkins); WXPN also carries some. |
| Fleisher Art Memorial (Tribe API) | 49 events in two months, nearly all paid art classes, which are not picks. |
| Free Library of Philadelphia | The biggest gap (Do215 has ~1 listing in six months), but `libwww.freelibrary.org` and `www.freelibrary.org` both return a Cloudflare managed challenge (403) to curl and to a headless browser, even after waiting. I did not try to get past it. Worth asking the library for a feed or checking for a LibCal/Communico/Eventbrite mirror. |
| Harriett's Bookshop (Eventbrite) | Eventbrite's organizer `showmore` endpoint returns 403 (CloudFront). The official API needs a token. Do215 already has 3. |
| Laurel Hill Cemetery (WP custom post type) | `event_post_type` REST items carry no event dates (empty `acf`). Mostly the same recurring tours. Do215 has 5. |
| Big Blue Marble Bookstore (Squarespace JSON) | 0 upcoming; last event 2026-10-31; ~1/month; Mt Airy (far). |
| Lavender Library (`lavenderlibrary.org`) | Redirects to lavenderlibrary.com, which is in **Sacramento** (PFLAG Sacramento, Bi+Pan Sacramento). Not Philadelphia. |
| Hive76 | An Eventbrite widget; already on the deprioritized-recurring list (Sunday open house). |
| Uncle Bobbie's | Wix; events render client-side. Do215 has 1. |
| Fire Museum Presents | Nuxt single-page app (needs JS or its hidden API). Do215 already has 3. |
| Exhumed Films, International House, Woodlands, ICA, Philly Fun Guide | Connection refused, TLS errors, or timeouts from here. Not pursued. |
| Secret Cinema | `secretcinema.org` now redirects to the unrelated London secretcinema.com. |
| Earlier drops (Songkick, Billy Penn, Philadelphia Citizen) | See `docs/COLLECTION_YIELD_INVESTIGATION.md` and `scripts/html_render.py`'s SOURCES comment. Nothing found here changes those decisions. |
