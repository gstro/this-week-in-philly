# TypeScript port: tiers and known reproduced bugs

Living notes for the Python → TypeScript rewrite (`scripts/` → `src/`). The
Python stays the production path until each tier is parity-verified and the
workflows are cut over. Ports follow `.claude/agents/ts-port-parity.md`.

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
| D | Cut `collection.yml` / `presentation.yml` / `collection-check.yml` / `runner.sh` over to `src/`, then delete `scripts/` and the Python toolchain | In progress: per-stage engine switches (`scripts/ci/pipeline.sh`, `runPresentation`, `targetWeek`; see `docs/DEV_ENVIRONMENT.md`). Planned (not yet done; no `ts` run has been verified on a runner): Collection on `ts` from Sun 2026-10-18, Presentation from Sun 2026-10-25, then delete the Python after two clean weeks of both |

`token_report.py` is a local dev tool (Selection token accounting from session
transcripts), not a pipeline stage; port it whenever convenient or drop it.

## Known bugs reproduced by the port

Ports reproduce Python behaviour byte-for-byte, bugs included, so parity can
be proven. These are the bugs that were found and deliberately kept. Fix them
in a dedicated PR (Python and TS together while both exist, or TS-only with a
"Divergences" entry, as PR #73 did for `htmlRender`).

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

### `event_parsers` — fixed in TS, still present in Python (production: Collection)

These parsers run every Sunday, so unlike the shelved modules above they
affect the published report today. Each fix is listed in the TS parser's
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

### `fetch_raw` / `proxy_session` / `fetch_page_text` — fixed in TS, still present in Python (production: Collection)

- **Mojibake in every Meetup source (confirmed live 2026-10-09):** Meetup serves its iCal feeds as `text/calendar` with no charset, and `requests` decodes any charset-less `text/*` body as ISO-8859-1. Every non-ASCII character in a Meetup title or description reaches `data/<week>/meetup-*.json` garbled (e.g. ☕ as `â\x98\x95`; 35 such sequences in `data/2026-10-05`), and from there Selection's input. `lib/http.ts` decodes with the declared charset, else UTF-8. On the same day's live pages, the TS fetch gave the same parsed events as the Python for every other source.
- **Proxied relay (latent; matters only behind an egress proxy):** a redirect was followed by Chromium directly, bypassing the proxy, and cookies were never sent back on relayed requests, so a challenge relying on a clearance cookie could loop. The TS follows redirects in the relay and forwards cookies.

### `collect_source` — fixed in TS, still present in Python (production: Collection)

- **A total failure could be written as an empty "ok" source.** The "every request failed" guard counts fetched items, and two collectors add items that aren't data. gcal adds a `_gcal_meta` marker entry, and PFS adds a per-(venue, day) entry whose page is `null`. So a venue calendar whose API call failed, or a PFS run where all six renders failed, wrote zero events as success. The yield check's floors were the only backstop. The TS throws "every request failed" for both.
- An inverted week window (`--week-end` before `--week-start`) made no requests and wrote an empty "ok" file, and an impossible date crashed with a traceback. The TS CLI rejects both with exit 2.
- **One malformed response crashed the whole source:** a do215 page that isn't a JSON object, or a WXPN `X-WP-TotalPages` header that isn't a number. The TS records the do215 page as a failed request, and treats the WXPN header as "no further pages".
- Live check (2026-10-09, week of 2026-10-12): every collector's output file was byte-identical to the Python's apart from `collected_at`, for do215 (660 events), Lightbox, PFS, Iffy Books and Wooden Shoe. WXPN failed the same way in both (see below).

### `collect_week` — fixed in TS, still present in Python (production: Collection)

- **cinéSPEAK will now fail every week it isn't rate-limited.** `collect_week.py` caps every fetch at 200,000 characters (`_MAX_FETCH_CHARS`, a leftover from printing feeds for a model). The page grew past that between the 2026-10-07 capture (~200,000 characters, every event inside the cap) and 2026-10-09 (~368,000, first event block ~270,000 in). Under the cap the parser sees no events and reports "markup may have changed". No committed run has hit this yet: earlier runs were either ok or 429s. The cap also hides r5's and phillygoth's later listings (r5: 17 of 45 events through December survive; phillygoth: 40 of 89), though both list soonest-first, so their target week is intact today. `collectWeek` parses whole pages. **Python fix:** pass no cap, or a far larger one, in `collect_simple`/`collect_rotunda`.
- `--week-start` must be a Monday; the Python accepted any date.
- Live check (2026-10-09, week of 2026-10-12): both full runs gave the same manifest, 20/22 ok (cinéSPEAK and WXPN failed; they differed only in WXPN's error text). 14 source files were byte-identical apart from `collected_at`. The other 7 that succeeded differed only by documented parser fixes (the Ask A Punk `/event/` links, Meetup mojibake, whitespace normalisation). With the cap removed, cinéSPEAK returned 2 events for the week.

### `spotify_lookup` — ported (Tier C)

- **A rate-limit ban hangs the Python (production) -- fixed 2026-10-11.** `common.make_spotify_client` now raises `SpotifyRateLimitedError` on a `Retry-After` over 60s, and `spotify_lookup.py` skips (keeping any earlier `_spotify.json`, else writing `{}`) so the report still renders; `spotify_playlist.py` already skipped on any exception. Both log their call count. Before the fix: spotipy sleeps through any `Retry-After`. On 2026-10-10 a day of repeated test runs got the app banned for 85,725s (~24h). Under such a ban `spotify_lookup.py` would sleep until the Actions job timed out, so Presentation would publish nothing. The TS aborts at once with exit 1 and writes nothing. **Tier D decision (made 2026-10-14): a Spotify failure never stops the report.** `runPresentation` (and `runner.sh`, for the period both engines exist) warns, skips the playlist and renders without Spotify links. The Python lookup was since changed to skip on a ban-length `Retry-After` (exit 0, keeping an earlier `_spotify.json` or writing `{}`); the TS exits 1 and writes nothing, and the orchestrator treats that as the same warning. The Python's per-call-count logging was not ported.
- **An auth failure wrote an all-null `_spotify.json`, exit 0** (each search caught spotipy's auth error and recorded "no match"). The TS fails up front, writing nothing. Transient token-endpoint errors are retried, and the token is refreshed near expiry or on a 401.
- A search result without a string `name`/URL is skipped instead of crashing the whole lookup from inside a worker thread. Names compare with `toLowerCase()` rather than `casefold()` (only differs for characters like "ß").
- Verified 2026-10-10: candidate extraction identical to the Python on all 4,495 event titles in `data/`, and a live lookup over the weeks of 2026-09-21, 09-28 and 10-05 wrote byte-identical `_spotify.json` files from both.

### `spotify_playlist` — ported (Tier C)

- **Wrong description on cross-month weeks (production, live today).** `playlist_description` formats only Monday's month, so a week spanning two months reads "September 28-4, 2026" (the playlists for 2026-08-31 and 2026-09-28 say this now), and over New Year one year covers both ends. The TS writes "September 28-October 4, 2026". Re-running a cross-month week rewrites its playlist description. **Python fix:** compare the months/years of Monday and Sunday.
- **A rate-limit ban hangs the Python,** as with `spotify_lookup` (spotipy sleeps through any `Retry-After`): here it would sit inside the `try` that is meant to make failures non-fatal, so the report would never render. The TS stops at once, says so, and exits 0 without a playlist link.
- Calls go through `lib/spotifyHttp.ts` (shared with `spotifyLookup`): retries, a 10s timeout, a 401 refreshes the user token once. A POST (create, append) is never retried after a timeout or 5xx, since the server may have acted and a retry would duplicate it (spotipy retries 5xx on POST); only a 429 is. The token refresh in `common.getSpotifyUserClient` now has a 10s timeout, so a hung accounts.spotify.com can't hang the non-fatal step.
- **Unverified live (by design, Tier C = dry-run only):** every write path (`POST /me/playlists`, `PUT /playlists/{id}`, `PUT`/`POST /playlists/{id}/items`) is checked only against a recording fake. Overflow adds send the documented `{"uris": [...]}` body where spotipy sent a bare array, and `GET /albums/{id}/tracks` has no trailing slash (spotipy's has one). The >100-track overflow path has also never run in production (the week of 2026-10-05 has 16 tracks). First live write: the Tier D cutover.
- Verified 2026-10-10: artist order, Top-3 flags, caps and playlist names are identical to the Python on all 11 committed weeks (`matchedArtists`/`capArtists`/`playlistName`); descriptions differ only on the two cross-month weeks.
- Verified live 2026-10-14 (week of 2026-10-12, after the ban lifted): the Python's `collect_track_uris` and the TS's `collectTrackUris` returned the same 138 URIs, in the same order, for the same 50 capped artists. This also confirms that the two small request differences from spotipy (`country=US` on artist albums, no trailing slash on `albums/{id}/tracks`) change nothing in the results. Read-only: one run of each, about 150 requests apiece, no rate limit, no writes.

### `calendar_create` — ported (Tier C)

- **Clearing could skip events — fixed in Python 2026-12-25.** `clear_target_week` deleted each page's events while still following `nextPageToken`; deleting shifts what the next page returns, so a week with more than one page of events could leave some behind. A normal week is 21 events (one page), so it never bit. The TS never reproduced this: it lists every id across all pages first, then deletes, and the Python now does the same (test: a fake whose pages shift on delete).
- **Clearing deleted last week's late events (production, inherited).** `events.list` returns every event overlapping the window, so a Sunday-night event running past midnight into Monday is deleted by the on-schedule run, taking its attendance signal with it. The TS skips events that started before the week. **Python fix:** the same.
- A delete answered 404/410 (already gone, or a retried delete whose first attempt landed) counts as deleted; the Python crashed mid-clear.
- **Retries:** googleapis retries list and delete on 5xx/429 (gaxios defaults, verified in `retry.js`) and never retries `events.insert` (POST), so a timeout can't create a duplicate entry. googleapiclient retried nothing.
- **The past-week guard is unchanged and ordered the same:** after the selections load, before events are built, before `--dry-run`, before any auth. All four incident-replay tests run with the service booby-trapped. `weekHasAlreadyBegun` is `monday < today` on Eastern dates (`todayEastern` in `lib/calendar.ts`); the "N day(s) ago" count is UTC-midnight date arithmetic.
- End times are a wall-clock add, as Python's aware-datetime add is; the offset is that of the resulting wall time (an event at 11:30 PM on 10-31 ends at `2026-11-01T02:30:00-05:00`); a wall time in the spring-forward gap takes the offset from before the change, as Python's zoneinfo does (checked against it). A time must be `H:MM AM/PM` (Python's strptime also took a one-digit minute).
- `lib/calendar.ts` now holds what `attendanceCheck` and `calendarCreate` share: the Eastern week window, `easternIso`, `todayEastern`, the paged `listWeekEvents` and the service types.
- Verified 2026-10-10: `buildEvent` output (231 events) and skip warnings are identical to the Python's `build_event` on all 11 committed weeks, and the CLI's stdout and exit code are byte-identical to the Python's for all 11 weeks under `--dry-run --force-calendar`, `--dry-run` (the past-week refusal) and no flags. **Unverified live (by design):** the clear and insert calls are checked only against a recording fake. First live write: the Tier D cutover.

### `oauth_bootstrap` and `spotify_oauth_bootstrap` — ported (Tier C)

One-time local consent tools, not pipeline stages. Both receive the browser redirect through `lib/loopback.ts`, which binds only the loopback host of the redirect URI, checks a random `state` (a request with the wrong state, path or method is answered and ignored) and gives up after 5 minutes. The authorize URL is always printed as well as opened. Nothing is written to disk; the token goes to stdout.

- **Google: a re-run could print `None` (Python).** Google issues a refresh token only on a first consent, and the Python's flow did not ask for `prompt=consent`, so re-running for an already-authorised account printed `None` instead of a token. The TS always asks for consent, uses PKCE and `127.0.0.1` (the Python used `localhost`), and fails if Google still returns no refresh token. The credentials file's own `auth_uri`/`token_uri` are ignored, so the client secret only goes to Google's fixed endpoints.
- **Spotify: no `state` check, and any token accepted (Python).** spotipy's listener did not verify `state`, and the script printed whatever token came back. The TS verifies `state`, fails on a response with no refresh token, and fails if the granted scope lacks `playlist-modify-public` or `playlist-read-private` (which would otherwise 403 at the first playlist write). Consent denied and a timeout give a clear message and exit 1; the Python hung or crashed.
- Errors print one line, never the client secret.
- **Unverified live (by design):** both are tested against local fake token endpoints with a fake "browser" that completes the redirect. A real consent has never been run from the port, and neither tool is needed again unless a token is revoked or the scope changes. The Python originals stay the documented route in `docs/SETUP.md` until Tier D.

### Open gaps (not port bugs)

- **cinéSPEAK also rate-limits (HTTP 429 on the 2026-09-21 and 2026-10-05 runs).** Independent of the cap above; a retry with backoff would cover it.

- **WXPN moved (fixed 2026-10-18):** `backend.xpn.org` stopped serving after the 2026-09-28 run (its TLS cert no longer covers the host and the origin answers "Unknown site"), so both stacks failed the same way. Both now read the Tribe Events API at `xpn.org/wp-json/tribe/events/v1/events`, which filters by date server-side (`per_page` caps at 50). The parser's input shape changed with it, so the old `wp/v2/event` fixture and its `acf.*` field handling are gone.

- `spotify_lookup`'s follower-count tie-break (#71) is inert: live artist search results carry no `followers`, so name clashes still follow Spotify's drifting order.
