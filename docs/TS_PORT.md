# TypeScript port: tiers and known reproduced bugs

Living notes for the Python → TypeScript rewrite (`scripts/` → `src/`).
**Production runs the TypeScript for both stages** (Collection since
2026-10-18, Presentation since 2026-10-25; see "Tier D status" below). The
Python is kept only as the rollback path. Ports follow
`.claude/agents/ts-port-parity.md`.

**Approach from Tier B on: idiomatic over faithful.** Tier A ports reproduced
the Python byte-for-byte, bugs and all, which in places meant emulating Python
itself (`htmlRender`'s Nunjucks escaping hook, `csvLog`'s copies of the `csv`
module and `difflib`). From Tier B on, ports use ordinary TypeScript libraries
and idioms, fix known Python bugs rather than copy them, and are checked for
"same results" on real inputs (e.g. `tests/fixtures/parse_events/real/`), with
every intentional difference listed in the module's "Divergences from the
Python". The Tier A emulation is being removed module by module: `htmlRender`
is done (plain Nunjucks autoescape, `Date`/`Intl`; checked as "same DOM" as the
Python on every committed week), and so are `csvLog`/`attendanceCheck`
(`csv-parse`/`csv-stringify`, a word-set similarity instead of `difflib`;
checked as the same parsed rows as the Python). The fetch layer uses Node's
undici (`EnvHttpProxyAgent` reads HTTP(S)_PROXY/NO_PROXY itself) and
Playwright for Node; it was checked by fetching every live source with both
stacks and comparing what the parsers extract.

## Tiers

The original migration plan (referenced by PR #36) was never committed; this
is the working definition from Tier B on.

| Tier | Scope | Status |
|---|---|---|
| A | Pure data transforms on committed files: `common`, `prepare_selection_input`, `merge_selections`, `check_selection`, `check_yield`, `html_render`, `csv_log`, `attendance_check` | Done (PRs #36–#75) |
| B | Collection — reads the web, writes only inside the repo: `event_parsers/*` (pure; fixture-tested), then `fetch_raw`, `proxy_session`, `fetch_page_text` (Playwright), `collect_source`, `collect_week` | Done: `event_parsers` → `src/eventParsers/`, `fetch_raw`/`proxy_session`/`fetch_page_text` → `fetchRaw`/`lib/http.ts`/`fetchPageText`, `collect_source` → `collectSource`, `collect_week` → `collectWeek` (PRs #76–#81) |
| C | Presentation's external steps: `spotify_lookup`, `spotify_playlist`, `calendar_create`, `oauth_bootstrap`, `spotify_oauth_bootstrap`. Mutating steps are tested in `--dry-run` only | Done: `spotify_lookup` → `spotifyLookup`, `spotify_playlist` → `spotifyPlaylist`, `calendar_create` → `calendarCreate`, `oauth_bootstrap` → `oauthBootstrap`, `spotify_oauth_bootstrap` → `spotifyOauthBootstrap` (PRs #82, #84, #86, #92) |
| D | Cut `collection.yml` / `presentation.yml` / `collection-check.yml` / `runner.sh` over to `src/`, then delete `scripts/` and the Python toolchain | Cut over: per-stage engine switches (`scripts/ci/pipeline.sh`, `runPresentation`, `targetWeek`; see `docs/DEV_ENVIRONMENT.md`). Collection runs `ts` from 2026-10-18 and Presentation from 2026-10-25. The planned exit, deleting the Python after two clean weeks of both, was met by 2026-11-15 but is not done: the Python has fallen behind and is the only rollback (see "Tier D status") |

`token_report.py` is a local dev tool (Selection token accounting from session
transcripts), not a pipeline stage; port it whenever convenient or drop it.

## Tier D status (checked 2026-12-25)

### Current state: production runs TypeScript

Both stages were switched with repo variables, not a PR (`gh variable list`):

| Stage | Variable | Set (UTC) | First `ts` run | Weeks on `ts` (to 2026-12-21) |
|---|---|---|---|---|
| Collection (`collection.yml`, `collection-check.yml`) | `COLLECTION_ENGINE=ts` | 2026-10-18 00:37 | scheduled run 2026-10-18 (week of 2026-10-19) | 10 |
| Presentation (`presentation.yml`) | `PRESENTATION_ENGINE=ts` | 2026-10-24 20:48 | 2026-10-25 (week of 2026-10-26). The 2026-10-18 dispatch still ran `python` | 9 |

- Every run log checked shows `ENGINE: ts` in the step env (`gh run view <id> --log`).
- The live writes that Tier C could only check in `--dry-run` now run every week. The 2026-12-20 Presentation log shows "Playlist synced. 40 tracks from 16 artists" and "Calendar sync complete. Cleared 0 stale events, created 15 events".
- Two scheduled Collection runs failed on `ts`, both at the yield floor: r5-productions wrote 0 on 2026-10-18 and wooden-shoe-books wrote 0 on 2026-11-22. Each was re-dispatched the same day and succeeded.
- The one real outage on `ts`: Do215 changed platform before the 2026-11-01 run, so the week of 2026-11-02 was first collected without it. It was re-collected the same day with `collectWeek --merge` after 06ef763, and e846cbd added the required-source gate. Its manifest now reads 21/21, like every week from 2026-10-19 to 2026-12-14. The week of 2026-12-21 is 20/21: WXPN failed with undici's `HTTP/2: "headers timeout after 20000"`, which is the TS fetch layer.

### What is left before the Python can be deleted

The planned exit criterion ("two clean weeks of both") was first met by the weeks of 2026-11-09 and 2026-11-16, so by 2026-11-15. What actually blocks deleting `scripts/` is that the Python is still the only rollback, and it has fallen behind the TS. Only three commits since the cutover changed one stack and not the other, all TS-only: e846cbd, 06ef763 and e1f5195 (#142, the month padding in item 1). Every other `src/`/`scripts/` commit since 2026-10-18 changed both (a4537bb, 6f082fd, 095cc05, e55581f). Items 1–4 come from those commits.

**Python behind the TS. Each of these bites a rollback:**

1. **Do215 collector.** `collect_do215` in `scripts/collect_source.py` still reads `/events/YYYY/M/D.json`, which has returned 404 since 2026-11-01. The TS moved to `/events/YYYY/MM/D/__data.json` (month zero-padded, day not: an unpadded January answers with a redirect instead of data, #142; 06ef763, `src/collectSource.ts` + `src/eventParsers/do215.ts` + `src/lib/devalue.ts`) and left `scripts/event_parsers/do215.py` untouched. A Python Collection loses Do215, which is most of the week (the week of 2026-11-02 was first collected with 178 events instead of ~500–680).
2. **Required-source gate.** `scripts/check_yield.py` has no `check_required_sources` (TS: `checkRequiredSources`, e846cbd), so `"required": true` in `data/expected_yield.json` is ignored. Combined with item 1, a Python run stays green with Do215 failed. That is the 2026-11-01 incident.
3. **`_playlist.json` orphan.** `NON_SOURCE_FILES` in `scripts/check_yield.py` lacks `_playlist.json` (added to `src/checkYield.ts` in e846cbd). Python `check_yield` therefore reports an orphan file on every published week. A new week has no playlist yet, so this only bites when a published week's manifest is re-checked, for example when `collection-check.yml` runs after a re-collect.
4. **`collectWeek --merge`** (06ef763), which re-collects named sources into an existing week, has no Python equivalent. It is a local CLI flag; `collection.yml` has no input for it.
5. **Calendar clear deletes while paging** (`clear_target_week` in `scripts/calendar_create.py`, see `calendar_create` below). #138 fixed it in both stacks; the late-event deletion below is still open.
6. **200,000-character fetch cap** (`scripts/collect_week.py`, see `collect_week` below). Open PR #135.

The older "still present in Python" bugs in the sections below also return on a rollback. The ones most likely to show:
- the dead Ask A Punk links and Meetup mojibake (Collection);
- the calendar clear deleting the previous week's late Sunday-night events;
- `html_render`'s dropped categories and missing `+`;
- the cross-month playlist description. The next run's week, 2026-12-28 → 2027-01-03, crosses both a month and a year.

**Making TS the only engine:**

7. **Defaults still say `python`.** See `inputs.engine || vars.<STAGE>_ENGINE || 'python'` in `.github/workflows/collection.yml`, `presentation.yml` and `collection-check.yml`, and `${ENGINE:-python}` in `scripts/ci/pipeline.sh`. Today, deleting a variable silently puts that stage back on Python, and for Collection that means item 1. Flip the defaults to `ts`, or remove the switch together with the Python.
8. **Delete the Python:**
   - code: `scripts/*.py`, `scripts/event_parsers/`, `scripts/runner.sh`, `scripts/requirements*.txt`, `scripts/dev/py.sh`;
   - Python tests: `tests/test_*.py`. `tests/fixtures/` and `tests/golden/` stay, because the vitest suite reads them;
   - toolchain: `pyproject.toml`, `.python-version`, the Python job in `.github/workflows/lint.yml`, and the `check:py`/`lint:py`/`typecheck:py`/`test:py`/`setup:py` scripts in `package.json`;
   - Claude Code config: the pytest permissions in `.claude/settings.json`, the `scripts/*.py` branch of `.claude/hooks/lint-edited.sh`, and the venv check in `.claude/hooks/session-start.sh`;
   - the wiring: `scripts/ci/pipeline.sh` itself, with the workflows calling `node dist/…` directly, as its header says.
9. **Port before deleting:**
   - `tests/test_selection_merge_guard.py` is a pytest test of `scripts/ci/selection_merge_guard.sh`, which stays. Move it to vitest.
   - `scripts/token_report.py` is a dev tool. Port it or drop it.
10. **Docs and skill text:**
    - `docs/SETUP.md` still names `scripts/oauth_bootstrap.py` / `spotify_oauth_bootstrap.py` as the consent route. The TS ports have never run a real consent.
    - `.claude/skills/philly-events-selection/SKILL.md` names the `*.py` modules throughout. The Selection Routine loads it, so change it in its own PR (`docs/DEV_ENVIRONMENT.md`, "Routine safety").
    - Update `CLAUDE.md`'s "Where things are" and "Commands".

### How to switch back

Each stage switches on its own and needs no PR (`docs/DEV_ENVIRONMENT.md`, "Pipeline engine"; `scripts/ci/pipeline.sh`):

1. Optional rehearsal, which writes nothing to `main`: `gh workflow run presentation.yml -f engine=python -f dry_run=true -f week_dir=data/<week>`. Use `collection.yml -f engine=python -f dry_run=true -f week_start=<monday>` for Collection.
2. **One run only:** dispatch with `-f engine=python`. The variable stays `ts`. `collection-check.yml` has no `engine` input and always follows `COLLECTION_ENGINE`.
3. **The whole stage:** `gh variable set PRESENTATION_ENGINE --body python` (or `COLLECTION_ENGINE`). Deleting the variable does the same thing, because unset means `python`, but setting it keeps the switch visible.
4. If the affected week has already run, re-dispatch it. A Presentation re-run before the week's Monday clears and rewrites that week's calendar and reuses the playlist by id. From Monday on, the past-week guard skips the calendar write.
5. To return: `gh variable set <VAR> --body ts`.

What a rollback leaves behind:
- **Presentation → `python`: should work, with the known bugs.** This rests on the commit audit above (every post-cutover Presentation change landed in both stacks), plus one offline check: on 2026-12-25 the Python `merge_selections.py` wrote a `_selections.json` for the week of 2026-12-21 identical to the committed TS one, and `check_selection.py` passed it. Nothing has re-run the whole Python Presentation since 2026-10-18. It reads the same `data/<week>/` files the TS wrote, and `_playlist.json` is reused by id. Expect item 5, the Python-only bugs listed above (the coming week's playlist description will be wrong), and a byte-level diff in `docs/weeks/<week>.html` that still parses to the same page (`node dist/compareHtml.js`).
- **Collection → `python`: not usable today.** Do215 fails and the run stays green (items 1 and 2). `collection-check.yml` switches to the Python `check_yield` along with it (item 3), and the 200k cap (item 6) cuts cinéSPEAK's page before its first event, as on 2026-10-12. Until items 1–3 are fixed in Python, fix a broken TS Collection forward (a PR, then re-dispatch on `ts`; one failed source can be re-collected into the week locally with `node dist/collectWeek.js --week-start <monday> --only <source> --merge`) rather than rolling back.

## Known bugs reproduced by the port

Tier A ports reproduced Python behaviour byte-for-byte, bugs included, so
parity could be proven; from Tier B on, ports fixed known bugs instead (see the
top of this file). Each section lists what was found and where it still
stands. "Still present in Python" now means it comes back on a rollback (see
"Tier D status"). Fix a bug in both stacks while both exist.

### `html_render` — fixed in TS by #73, still present in Python

- Non-canonical categories are silently dropped from the day blocks.
- Top 3 times never get the `+` (multiple showtimes) suffix.
- An empty `matched_text` produces an empty `<a>`.
- `SOURCE_SPLIT_RE` splits on commas inside Meetup group names.
- `date.fromisoformat` accepts `20260622` / `2026-W26-1`, which can produce bogus canonical URLs and index rows.
- `check_yield_floor` raises `TypeError` on `"events": null`.
- `tests/test_html_render.py:124-126` wrongly says autoescape leaves `'` as-is (it writes `&#39;`).

### `csv_log` — fixed in TS (except where noted), still present in Python (shelved; not in `runner.sh`)

- `open()` has no `encoding=`, so the log's encoding follows the machine's locale (TS always uses UTF-8).
- A zero-byte existing log never gets a header; a log without a trailing newline gets the first new row glued onto its last line.
- Idempotency only works across runs: a duplicate `(week_of, title)` within one week is written twice.
- Editing a title breaks the `(week_of, title)` key, so the event is logged again. **Still present in TS** (it's inherent to the key).
- A Spotify entry without `spotify_url` raises `KeyError`; `honorable_mentions: null` raises `TypeError`.

### `attendance_check` — fixed in TS (except where noted), still present in Python (shelved; not in `runner.sh`)

- **The log is emptied before rows are validated.** `open(log_path, "w")` truncates first, then `DictWriter` raises on a row longer than the header or a header with no `attended` column, leaving the log cut short. The TS validates the whole log first and writes via temp file + rename. **The Python must be fixed (or replaced by the TS) before the attendance loop is re-enabled.**
- `--dry-run` still calls Google Calendar (read-only); it only skips the CSV write. **Kept in TS** (reading is harmless).
- A blank first line in the log gives `KeyError 'city'` instead of a clear error.
- **Data quirk, not a bug:** the v1 picks log uses each event's date as `week_of` for 2026-06-08 through 06-21, so attendance can't match those rows by week in either implementation. Matters only if the loop is run over that history.

### `event_parsers` — fixed in TS, still present in Python (rollback path: Collection)

These parsers run every Sunday, so unlike the shelved modules above the
Python bugs would reach the published report on a Collection rollback. Each fix is listed in the TS parser's
"Divergences from the Python".

- **Broken links (confirmed live):** `philly_ask_a_punk` builds `https://philly.askapunk.net/<slug>`, which returns 404; the real page is `/event/<slug>` (checked 2026-10-07). Every Ask A Punk link in published reports is dead.
- **Silent wrong data:**
  - `r5_productions`: `find_previous(id="eventDate")` gives a listing with no date of its own the previous event's date.
  - `do215`: an explicit `null` title or permalink is written as `"None"` / `"https://do215.comNone"`.
  - `philly_ask_a_punk`: a string `tags` is joined character by character; a multi-day event that started before the week keeps its pre-week start date.
  - `lightbox`: a JSON-LD `PostalAddress` object in `location.address` lands in the venue as a Python dict repr; `"@type": ["Event"]` is skipped.
  - `_ical`: only a space continues a folded line (RFC 5545 also allows a tab); an escaped backslash followed by `n` becomes backslash + newline; `\N` is never unescaped.
- **One bad record fails the whole source** (uncaught exception): an impossible time in `luma`, `meetup`, `cinespeak` or `philadelphia_film_society` ("7:75 pm"); wrong JSON types in `philly_ask_a_punk`, `do215`, `lightbox`, `gcal`, `wxpn`, `philadelphia_film_society`. The TS skips that record with a stderr warning instead, but throws `ParseError` if *every* record is malformed, so a format change still marks the source failed rather than an empty "ok". (`the_rotunda`'s `isdigit()`/`int()` mismatch on "²" is avoided in TS by matching only ASCII digits; such a cell is ignored.)
- A *partial* malformed-record skip is reported in the source's manifest `note` by `collectWeek` (`skipped N malformed record(s): ...`), next to any failed requests.
- **Unpinned Python patch level:** CPython's `html.parser` changed across 2025's 3.12.x security releases, and `.python-version` / `collection-check.yml` pin only `3.12`; `beautifulsoup4` is unpinned too. Collection's output can shift with the runner image.
- **Unverified:** `luma` treats a start time without a trailing `Z` as UTC (kept as-is in TS).

### `fetch_raw` / `proxy_session` / `fetch_page_text` — fixed in TS, still present in Python (rollback path: Collection)

- **Mojibake in every Meetup source (confirmed live 2026-10-09):** Meetup serves its iCal feeds as `text/calendar` with no charset, and `requests` decodes any charset-less `text/*` body as ISO-8859-1. Every non-ASCII character in a Meetup title or description reaches `data/<week>/meetup-*.json` garbled (e.g. ☕ as `â\x98\x95`; 35 such sequences in `data/2026-10-05`), and from there Selection's input. `lib/http.ts` decodes with the declared charset, else UTF-8. On the same day's live pages, the TS fetch gave the same parsed events as the Python for every other source.
- **Proxied relay (latent; matters only behind an egress proxy):** a redirect was followed by Chromium directly, bypassing the proxy, and cookies were never sent back on relayed requests, so a challenge relying on a clearance cookie could loop. The TS follows redirects in the relay and forwards cookies.

### `collect_source` — fixed in TS, still present in Python (rollback path: Collection)

- **A total failure could be written as an empty "ok" source.** The "every request failed" guard counts fetched items, and two collectors add items that aren't data. gcal adds a `_gcal_meta` marker entry, and PFS adds a per-(venue, day) entry whose page is `null`. So a venue calendar whose API call failed, or a PFS run where all six renders failed, wrote zero events as success. The yield check's floors were the only backstop. The TS throws "every request failed" for both.
- An inverted week window (`--week-end` before `--week-start`) made no requests and wrote an empty "ok" file, and an impossible date crashed with a traceback. The TS CLI rejects both with exit 2.
- **One malformed response crashed the whole source:** a do215 page that isn't a JSON object, or a WXPN `X-WP-TotalPages` header that isn't a number. The TS records the do215 page as a failed request, and treats the WXPN header as "no further pages".
- Live check (2026-10-09, week of 2026-10-12): every collector's output file was byte-identical to the Python's apart from `collected_at`, for do215 (660 events), Lightbox, PFS, Iffy Books and Wooden Shoe. WXPN failed the same way in both (see below).

### `collect_week` — fixed in TS, still present in Python (rollback path: Collection)

- **cinéSPEAK will now fail every week it isn't rate-limited** (until #135 lifts the cap; drop this entry when it merges). `collect_week.py` caps every fetch at 200,000 characters (`_MAX_FETCH_CHARS`, a leftover from printing feeds for a model). The page grew past that between the 2026-10-07 capture (~200,000 characters, every event inside the cap) and 2026-10-09 (~368,000, first event block ~270,000 in). Under the cap the parser sees no events and reports "markup may have changed". No committed run has hit this yet: earlier runs were either ok or 429s. The cap also hides r5's and phillygoth's later listings (r5: 17 of 45 events through December survive; phillygoth: 40 of 89), though both list soonest-first, so their target week is intact today. `collectWeek` parses whole pages. **Python fix:** pass no cap, or a far larger one, in `collect_simple`/`collect_rotunda`.
- `--week-start` must be a Monday; the Python accepted any date.
- Live check (2026-10-09, week of 2026-10-12): both full runs gave the same manifest, 20/22 ok (cinéSPEAK and WXPN failed; they differed only in WXPN's error text). 14 source files were byte-identical apart from `collected_at`. The other 7 that succeeded differed only by documented parser fixes (the Ask A Punk `/event/` links, Meetup mojibake, whitespace normalisation). With the cap removed, cinéSPEAK returned 2 events for the week.

### `spotify_lookup` — ported (Tier C)

- **A rate-limit ban hangs the Python (production) -- fixed 2026-10-11.** `common.make_spotify_client` now raises `SpotifyRateLimitedError` on a `Retry-After` over 60s, and `spotify_lookup.py` skips (keeping any earlier `_spotify.json`, else writing `{}`) so the report still renders; `spotify_playlist.py` already skipped on any exception. Both log their call count. Before the fix: spotipy sleeps through any `Retry-After`. On 2026-10-10 a day of repeated test runs got the app banned for 85,725s (~24h). Under such a ban `spotify_lookup.py` would sleep until the Actions job timed out, so Presentation would publish nothing. The TS aborts at once with exit 1 and writes nothing. **Tier D decision (made 2026-10-14): a Spotify failure never stops the report.** `runPresentation` (and `runner.sh`, for the period both engines exist) warns, skips the playlist and renders without Spotify links. The Python lookup was since changed to skip on a ban-length `Retry-After` (exit 0, keeping an earlier `_spotify.json` or writing `{}`); the TS exits 1 and writes nothing, and the orchestrator treats that as the same warning. The Python's per-call-count logging was not ported.
- **An auth failure wrote an all-null `_spotify.json`, exit 0** (each search caught spotipy's auth error and recorded "no match"). The TS fails up front, writing nothing. Transient token-endpoint errors are retried, and the token is refreshed near expiry or on a 401.
- A search result without a string `name`/URL is skipped instead of crashing the whole lookup from inside a worker thread. Names compare with `toLowerCase()` rather than `casefold()` (only differs for characters like "ß").
- Verified 2026-10-10: candidate extraction identical to the Python on all 4,495 event titles in `data/`, and a live lookup over the weeks of 2026-09-21, 09-28 and 10-05 wrote byte-identical `_spotify.json` files from both.

### `spotify_playlist` — ported (Tier C)

- **Wrong description on cross-month weeks (Python only; returns on a Presentation rollback).** `playlist_description` formats only Monday's month, so a week spanning two months reads "September 28-4, 2026" (the playlists for 2026-08-31 and 2026-09-28 say this now), and over New Year one year covers both ends. The TS writes "September 28-October 4, 2026". Re-running a cross-month week rewrites its playlist description. **Python fix:** compare the months/years of Monday and Sunday.
- **A rate-limit ban hangs the Python,** as with `spotify_lookup` (spotipy sleeps through any `Retry-After`): here it would sit inside the `try` that is meant to make failures non-fatal, so the report would never render. The TS stops at once, says so, and exits 0 without a playlist link.
- Calls go through `lib/spotifyHttp.ts` (shared with `spotifyLookup`): retries, a 10s timeout, a 401 refreshes the user token once. A POST (create, append) is never retried after a timeout or 5xx, since the server may have acted and a retry would duplicate it (spotipy retries 5xx on POST); only a 429 is. The token refresh in `common.getSpotifyUserClient` now has a 10s timeout, so a hung accounts.spotify.com can't hang the non-fatal step.
- **Tier C checked every write path only against a recording fake** (`POST /me/playlists`, `PUT /playlists/{id}`, `PUT`/`POST /playlists/{id}/items`). Overflow adds send the documented `{"uris": [...]}` body where spotipy sent a bare array, and `GET /albums/{id}/tracks` has no trailing slash (spotipy's has one). The >100-track overflow path has also never run in production (the week of 2026-10-05 has 16 tracks). **Live since 2026-10-25:** create/replace has run every week on `ts` (e.g. 2026-12-20: "Playlist synced. 40 tracks from 16 artists"); the overflow path still has not.
- Verified 2026-10-10: artist order, Top-3 flags, caps and playlist names are identical to the Python on all 11 committed weeks (`matchedArtists`/`capArtists`/`playlistName`); descriptions differ only on the two cross-month weeks.
- Verified live 2026-10-14 (week of 2026-10-12, after the ban lifted): the Python's `collect_track_uris` and the TS's `collectTrackUris` returned the same 138 URIs, in the same order, for the same 50 capped artists. This also confirms that the two small request differences from spotipy (`country=US` on artist albums, no trailing slash on `albums/{id}/tracks`) change nothing in the results. Read-only: one run of each, about 150 requests apiece, no rate limit, no writes.

### `calendar_create` — ported (Tier C)

- **Clearing could skip events (production).** `clear_target_week` deletes each page's events while still following `nextPageToken`; deleting shifts what the next page returns, so a week with more than one page of events can leave some behind. A normal week is 21 events (one page), so it hasn't bitten. The TS lists every id across all pages first, then deletes. **Python fix:** the same.
- **Clearing deleted last week's late events (production, inherited).** `events.list` returns every event overlapping the window, so a Sunday-night event running past midnight into Monday is deleted by the on-schedule run, taking its attendance signal with it. The TS skips events that started before the week. **Python fix:** the same.
- A delete answered 404/410 (already gone, or a retried delete whose first attempt landed) counts as deleted; the Python crashed mid-clear.
- **Retries:** googleapis retries list and delete on 5xx/429 (gaxios defaults, verified in `retry.js`) and never retries `events.insert` (POST), so a timeout can't create a duplicate entry. googleapiclient retried nothing.
- **The past-week guard is unchanged and ordered the same:** after the selections load, before events are built, before `--dry-run`, before any auth. All four incident-replay tests run with the service booby-trapped. `weekHasAlreadyBegun` is `monday < today` on Eastern dates (`todayEastern` in `lib/calendar.ts`); the "N day(s) ago" count is UTC-midnight date arithmetic.
- End times are a wall-clock add, as Python's aware-datetime add is; the offset is that of the resulting wall time (an event at 11:30 PM on 10-31 ends at `2026-11-01T02:30:00-05:00`); a wall time in the spring-forward gap takes the offset from before the change, as Python's zoneinfo does (checked against it). A time must be `H:MM AM/PM` (Python's strptime also took a one-digit minute).
- `lib/calendar.ts` now holds what `attendanceCheck` and `calendarCreate` share: the Eastern week window, `easternIso`, `todayEastern`, the paged `listWeekEvents` and the service types.
- Verified 2026-10-10: `buildEvent` output (231 events) and skip warnings are identical to the Python's `build_event` on all 11 committed weeks, and the CLI's stdout and exit code are byte-identical to the Python's for all 11 weeks under `--dry-run --force-calendar`, `--dry-run` (the past-week refusal) and no flags. **Live since 2026-10-25:** clear and insert have run every week on `ts` (e.g. 2026-12-20: "Cleared 0 stale events, created 15 events").

### `oauth_bootstrap` and `spotify_oauth_bootstrap` — ported (Tier C)

One-time local consent tools, not pipeline stages. Both receive the browser redirect through `lib/loopback.ts`, which binds only the loopback host of the redirect URI, checks a random `state` (a request with the wrong state, path or method is answered and ignored) and gives up after 5 minutes. The authorize URL is always printed as well as opened. Nothing is written to disk; the token goes to stdout.

- **Google: a re-run could print `None` (Python).** Google issues a refresh token only on a first consent, and the Python's flow did not ask for `prompt=consent`, so re-running for an already-authorised account printed `None` instead of a token. The TS always asks for consent, uses PKCE and `127.0.0.1` (the Python used `localhost`), and fails if Google still returns no refresh token. The credentials file's own `auth_uri`/`token_uri` are ignored, so the client secret only goes to Google's fixed endpoints.
- **Spotify: no `state` check, and any token accepted (Python).** spotipy's listener did not verify `state`, and the script printed whatever token came back. The TS verifies `state`, fails on a response with no refresh token, and fails if the granted scope lacks `playlist-modify-public` or `playlist-read-private` (which would otherwise 403 at the first playlist write). Consent denied and a timeout give a clear message and exit 1; the Python hung or crashed.
- Errors print one line, never the client secret.
- **Unverified live (by design):** both are tested against local fake token endpoints with a fake "browser" that completes the redirect. A real consent has never been run from the port, and neither tool is needed again unless a token is revoked or the scope changes. The Python originals stay the documented route in `docs/SETUP.md` until Tier D.

### Open gaps (not port bugs)

- **cinéSPEAK also rate-limits (HTTP 429 on the 2026-09-21 and 2026-10-05 runs).** Independent of the cap above; a retry with backoff would cover it (open PR #137, both stacks).

- **WXPN moved (fixed 2026-10-18):** `backend.xpn.org` stopped serving after the 2026-09-28 run (its TLS cert no longer covers the host and the origin answers "Unknown site"), so both stacks failed the same way. Both now read the Tribe Events API at `xpn.org/wp-json/tribe/events/v1/events`, which filters by date server-side (`per_page` caps at 50). The parser's input shape changed with it, so the old `wp/v2/event` fixture and its `acf.*` field handling are gone.

- `spotify_lookup`'s follower-count tie-break (#71) is inert: live artist search results carry no `followers`, so name clashes still follow Spotify's drifting order.
