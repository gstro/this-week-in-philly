// Tests for collectSource.ts: fetch orchestration (pagination, per-day loops,
// partial vs total failure) against canned responses. The parsers it hands
// results to have their own real-capture tests in eventParsers/.

import { existsSync, mkdtempSync, readFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

import { Response } from "undici";
import { beforeEach, describe, expect, it, vi } from "vitest";

import {
  COLLECTORS,
  MAX_PAGES_GCAL,
  MAX_PAGES_PER_DAY,
  MAX_PAGES_WXPN,
  buildOutput,
  collectDo215,
  collectLightbox,
  collectPhiladelphiaFilmSociety,
  collectWxpn,
  datesBetween,
  easternTimestamp,
  run,
  utcTimestamp,
} from "./collectSource.js";
import { ParseError } from "./eventParsers/index.js";
import { fetchPageText } from "./fetchPageText.js";
import { dayPagePayload } from "./lib/devalueTestUtil.js";
import { HttpError, RateLimitedError, get } from "./lib/http.js";

vi.mock("./lib/http.js", async (importActual) => ({ ...(await importActual<object>()), get: vi.fn() }));
vi.mock("./fetchPageText.js", () => ({ fetchPageText: vi.fn() }));

const listEvents = vi.fn();
const getCalendarService = vi.fn((): object => ({ events: { list: listEvents } }));
vi.mock("./common.js", () => ({ CALENDAR_TIMEZONE: "America/New_York", getCalendarService }));

type Canned = string | object | Error | { body: object; headers: Record<string, string> };

/** Route `get` by exact URL; an unexpected URL fails the test. */
function serve(routes: Record<string, Canned>): string[] {
  const requested: string[] = [];
  vi.mocked(get).mockImplementation((url: string) => {
    requested.push(url);
    const route = routes[url];
    if (route === undefined) throw new Error(`unexpected URL requested: ${url}`);
    if (route instanceof Error) return Promise.reject(route);
    if (typeof route === "string") return Promise.resolve(new Response(route));
    if ("headers" in route && "body" in route) return Promise.resolve(new Response(JSON.stringify(route.body), { headers: route.headers }));
    return Promise.resolve(new Response(JSON.stringify(route)));
  });
  return requested;
}

// A do215 event the real parser accepts (the SvelteKit listing's shape).
function do215Event(id: number, day: string): object {
  const [year, month, dayOfMonth] = day.split("-").map(Number) as [number, number, number];
  return {
    id,
    title: `Event ${String(id)}`,
    permalink: `/events/${String(year)}/${String(month)}/${String(dayOfMonth)}/event-${String(id)}`,
    event_type: "single_day",
    occurrence_date: day,
    tz_adjusted_begin_time: `${day}T20:00:00-04:00`,
    venue: { id: 7, title: "Venue" },
  };
}

beforeEach(() => {
  vi.mocked(get).mockReset();
  vi.mocked(fetchPageText).mockReset();
  listEvents.mockReset();
  getCalendarService.mockClear();
});

describe("dates", () => {
  it("lists every date in the window, across a month end", () => {
    expect(datesBetween("2026-09-28", "2026-10-04")).toEqual([
      "2026-09-28", "2026-09-29", "2026-09-30", "2026-10-01", "2026-10-02", "2026-10-03", "2026-10-04",
    ]);
  });

  it("gives Philadelphia's offset for the day, DST included", () => {
    expect(easternTimestamp("2026-10-12", "00:00:00")).toBe("2026-10-12T00:00:00-04:00");
    expect(easternTimestamp("2026-12-06", "23:59:59.999")).toBe("2026-12-06T23:59:59.999-05:00");
  });

  it("uses the offset in force at the end of a DST switch-over Sunday", () => {
    expect(easternTimestamp("2026-11-01", "23:59:59.999")).toBe("2026-11-01T23:59:59.999-05:00");
    expect(easternTimestamp("2026-03-08", "23:59:59.999")).toBe("2026-03-08T23:59:59.999-04:00");
  });
});

describe("do215", () => {
  const dayUrl = (day: number): string => `https://do215.com/events/2026/10/${String(day)}/__data.json`;
  const base = dayUrl(12);

  it("pages each day until total_pages, building unpadded day URLs", async () => {
    const requested = serve({
      [base]: dayPagePayload([do215Event(1, "2026-10-12")], 2),
      [`${base}?page=2`]: dayPagePayload([do215Event(2, "2026-10-12")], 2),
      [dayUrl(13)]: dayPagePayload([], 1, "2026-10-13"),
    });
    const { events, failed } = await collectDo215("2026-10-12", "2026-10-13");
    expect(requested).toEqual([base, `${base}?page=2`, dayUrl(13)]);
    expect(events.map((event) => event.title)).toEqual(["Event 1", "Event 2"]);
    expect(failed).toEqual([]);
  });

  it("zero-pads a single-digit month (Do215 redirects 2027/1/1) but not the day", async () => {
    const jan1 = "https://do215.com/events/2027/01/1/__data.json";
    const requested = serve({ [jan1]: dayPagePayload([do215Event(1, "2027-01-01")], 1, "2027-01-01") });
    const { events, failed } = await collectDo215("2027-01-01", "2027-01-01");
    expect(requested).toEqual([jan1]);
    expect(events).toHaveLength(1);
    expect(failed).toEqual([]);
  });

  it(`stops at ${String(MAX_PAGES_PER_DAY)} pages a day and records the truncation`, async () => {
    const routes: Record<string, Canned> = {};
    for (let page = 1; page <= MAX_PAGES_PER_DAY + 2; page++) {
      routes[page === 1 ? base : `${base}?page=${String(page)}`] = dayPagePayload([do215Event(page, "2026-10-12")], MAX_PAGES_PER_DAY + 2);
    }
    const requested = serve(routes);
    const { events, failed } = await collectDo215("2026-10-12", "2026-10-12");
    expect(requested).toHaveLength(MAX_PAGES_PER_DAY);
    expect(events).toHaveLength(MAX_PAGES_PER_DAY);
    expect(failed).toEqual([`${base} (truncated: ${String(MAX_PAGES_PER_DAY + 2)} pages exist, fetching only the first ${String(MAX_PAGES_PER_DAY)})`]);
  });

  it("reaches a page past the old cap of 6 (a 143-event Saturday is 8 pages)", async () => {
    const routes: Record<string, Canned> = {};
    for (let page = 1; page <= 8; page++) {
      routes[page === 1 ? base : `${base}?page=${String(page)}`] = dayPagePayload([do215Event(page, "2026-10-12")], 8);
    }
    serve(routes);
    const { events, failed } = await collectDo215("2026-10-12", "2026-10-12");
    expect(events).toHaveLength(8);
    expect(failed).toEqual([]);
  });

  it("records a failed page or an unrecognisable page and carries on", async () => {
    serve({
      [base]: dayPagePayload([do215Event(1, "2026-10-12")], 3),
      [`${base}?page=2`]: new HttpError(503, `${base}?page=2`, "Service Unavailable"),
      [`${base}?page=3`]: "[1, 2]",
    });
    const { events, failed } = await collectDo215("2026-10-12", "2026-10-12");
    expect(events).toHaveLength(1);
    expect(failed).toEqual([
      `${base}?page=2 (HTTP 503 Service Unavailable for ${base}?page=2)`,
      expect.stringContaining(`${base}?page=3 (response isn't a SvelteKit data payload`) as unknown as string,
    ]);
  });

  it("stops asking do215 after a Retry-After over the cap, keeping what it has", async () => {
    const requested = serve({
      [base]: dayPagePayload([do215Event(1, "2026-10-12")], 1),
      [dayUrl(13)]: new RateLimitedError("wait 120"),
    });
    const { events, failed } = await collectDo215("2026-10-12", "2026-10-15");
    expect(requested).toEqual([base, dayUrl(13)]);
    expect(events.map((event) => event.title)).toEqual(["Event 1"]);
    expect(failed).toEqual([`${dayUrl(13)} (wait 120)`]);
  });

  it("throws when every request failed instead of returning nothing", async () => {
    serve({ [base]: new Error("down"), [dayUrl(13)]: new Error("down") });
    await expect(collectDo215("2026-10-12", "2026-10-13")).rejects.toThrow(
      new ParseError(`every request failed (2 attempted); first: ${base} (down)`),
    );
  });

  it("throws, rather than write an empty week, when the site stops sending the listing", async () => {
    // The 2026-11-01 failure mode in a new coat: every URL answers 200, none carries a listing.
    serve({ [base]: { type: "data", nodes: [{ type: "skip" }] } });
    await expect(collectDo215("2026-10-12", "2026-10-12")).rejects.toThrow(/every request failed \(1 attempted\).*no data node carries 'browse'/);
  });

  it("an empty week with no failures is a real empty result", async () => {
    serve({ [base]: dayPagePayload([], 1) });
    expect(await collectDo215("2026-10-12", "2026-10-12")).toEqual({ events: [], failed: [] });
  });
});


describe("wxpn", () => {
  const page = (n: number): string =>
    `https://xpn.org/wp-json/tribe/events/v1/events?per_page=50&page=${String(n)}&start_date=2026-10-19&end_date=2026-10-25`;
  const body = (totalPages: unknown, events: unknown[] = []): { events: unknown[]; total_pages: unknown } => ({ events, total_pages: totalPages });

  it("pages until total_pages", async () => {
    const requested = serve({ [page(1)]: body(2), [page(2)]: body(2) });
    expect(await collectWxpn("2026-10-19", "2026-10-25")).toEqual({ events: [], failed: [] });
    expect(requested).toEqual([page(1), page(2)]);
  });

  it(`stops at ${String(MAX_PAGES_WXPN)} pages`, async () => {
    const routes: Record<string, Canned> = {};
    for (let n = 1; n <= 8; n++) routes[page(n)] = body(99);
    expect(serve(routes)).toBeDefined();
    await collectWxpn("2026-10-19", "2026-10-25");
    expect(vi.mocked(get)).toHaveBeenCalledTimes(MAX_PAGES_WXPN);
  });

  it("a garbage page count means no further pages, not a crash", async () => {
    const requested = serve({ [page(1)]: body("lots") });
    await collectWxpn("2026-10-19", "2026-10-25");
    expect(requested).toEqual([page(1)]);
  });

  it("stops paging after a Retry-After over the cap", async () => {
    const requested = serve({ [page(1)]: body(3), [page(2)]: new RateLimitedError("wait 120") });
    // Page 1 had no events, so nothing was collected: the source fails as a whole.
    await expect(collectWxpn("2026-10-19", "2026-10-25")).rejects.toThrow(/every request failed \(1 attempted\).*page=2.*wait 120/);
    expect(requested).toEqual([page(1), page(2)]);
  });

  it("a page without an events array counts as a failed request", async () => {
    serve({ [page(1)]: { code: "rest_no_route" } });
    await expect(collectWxpn("2026-10-19", "2026-10-25")).rejects.toThrow(/every request failed .*expected a JSON object with an 'events' array/);
  });
});

describe("lightbox", () => {
  const home = "https://www.lightboxfilmcenter.org/";
  // Minimal index markup parseIndex recognises (see eventParsers/lightbox.test.ts).
  const index = (hrefs: string[]): string =>
    `<html><body>${hrefs.map((href, i) => `<div data-hook="events-card"><a data-hook="title" href="${href}">Film ${String(i)}</a></div>`).join("")}</body></html>`;

  it("fetches the index, then every detail page, keeping going past a broken one", async () => {
    const a = "https://www.lightboxfilmcenter.org/event-details/a";
    const b = "https://www.lightboxfilmcenter.org/event-details/b";
    const requested = serve({ [home]: index([a, b]), [a]: new Error("timeout"), [b]: "<html></html>" });
    const { failed } = await collectLightbox("2026-10-12", "2026-10-18");
    expect(requested).toEqual([home, a, b]);
    expect(failed).toEqual([`${a} (timeout)`]);
  });

  it("stops fetching detail pages after a Retry-After over the cap, keeping every film", async () => {
    const [a, b, c] = ["a", "b", "c"].map((slug) => `https://www.lightboxfilmcenter.org/event-details/${slug}`) as [string, string, string];
    const requested = serve({ [home]: index([a, b, c]), [a]: new RateLimitedError("wait 120") });
    const { failed } = await collectLightbox("2026-10-12", "2026-10-18");
    expect(requested).toEqual([home, a]);
    expect(failed).toEqual([`${a} (wait 120)`]);
  });

  it("a failed index fetch is a ParseError", async () => {
    serve({ [home]: new Error("down") });
    await expect(collectLightbox("2026-10-12", "2026-10-18")).rejects.toThrow(
      new ParseError("failed to fetch or parse the lightbox-film-center homepage: down"),
    );
  });

  it("a structurally broken index is a ParseError", async () => {
    serve({ [home]: "<html><body>redesigned</body></html>" });
    await expect(collectLightbox("2026-10-12", "2026-10-18")).rejects.toBeInstanceOf(ParseError);
  });
});

describe("philadelphia film society", () => {
  it("renders all 3 venues on the week's Wednesday and Saturday, isolating failures", async () => {
    vi.mocked(fetchPageText).mockImplementation((url: string) =>
      url.includes("bourse") && url.endsWith("2026-10-17") ? Promise.reject(new Error("timeout")) : Promise.resolve("no showtimes"),
    );
    const { failed } = await collectPhiladelphiaFilmSociety("2026-10-12", "2026-10-18");
    const urls = vi.mocked(fetchPageText).mock.calls.map(([url]) => url);
    expect(urls).toHaveLength(6);
    expect(urls.filter((url) => url.endsWith("?date=2026-10-14"))).toHaveLength(3);
    expect(urls.filter((url) => url.endsWith("?date=2026-10-17"))).toHaveLength(3);
    expect(failed).toEqual(["https://www.fandango.com/pfs-bourse-theater-aadjc/theater-page?date=2026-10-17 (timeout)"]);
  });

  it("throws when every render failed", async () => {
    vi.mocked(fetchPageText).mockRejectedValue(new Error("no browser"));
    await expect(collectPhiladelphiaFilmSociety("2026-10-12", "2026-10-18")).rejects.toThrow(/every request failed \(6 attempted\)/);
  });

  it("throws when every render came back blank", async () => {
    vi.mocked(fetchPageText).mockResolvedValue("");
    await expect(collectPhiladelphiaFilmSociety("2026-10-12", "2026-10-18")).rejects.toThrow(/every request failed \(6 attempted\).*blank page/);
  });
});

describe("venue calendars", () => {
  const item = { summary: "Zine night", start: { dateTime: "2026-10-14T19:00:00-04:00" }, htmlLink: "https://calendar.google.com/x", status: "confirmed" };

  it("pages through the Calendar API over the Eastern week and fills venue gaps", async () => {
    listEvents
      .mockResolvedValueOnce({ data: { items: [item], nextPageToken: "p2" } })
      .mockResolvedValueOnce({ data: { items: [{ ...item, summary: "Reading" }] } });
    const { events, failed } = await COLLECTORS["iffy-books"]!("2026-10-12", "2026-10-18");
    expect(failed).toEqual([]);
    expect(events.map((event) => [event.title, event.venue])).toEqual([
      ["Zine night", "Iffy Books, 404 S. 20th St., Philadelphia, PA 19146"],
      ["Reading", "Iffy Books, 404 S. 20th St., Philadelphia, PA 19146"],
    ]);
    expect(listEvents.mock.calls[0]?.[0]).toMatchObject({
      calendarId: "uim84nkq226inhhqa44v98foigjak9us@import.calendar.google.com",
      timeMin: "2026-10-12T00:00:00-04:00",
      timeMax: "2026-10-18T23:59:59.999-04:00",
      singleEvents: true,
    });
    expect(listEvents.mock.calls[1]?.[0]).toMatchObject({ pageToken: "p2" });
  });

  it("keeps the pages already read when a later page fails", async () => {
    listEvents.mockResolvedValueOnce({ data: { items: [item], nextPageToken: "p2" } }).mockRejectedValueOnce(new Error("quota"));
    const { events, failed } = await COLLECTORS["wooden-shoe-books"]!("2026-10-12", "2026-10-18");
    expect(events).toHaveLength(1);
    expect(failed).toEqual(["wooden-shoe-books calendar page (token=p2) (quota)"]);
  });

  it(`stops after ${String(MAX_PAGES_GCAL)} pages of an endless nextPageToken`, async () => {
    listEvents.mockResolvedValue({ data: { items: [], nextPageToken: "again" } });
    await COLLECTORS["iffy-books"]!("2026-10-12", "2026-10-18");
    expect(listEvents).toHaveBeenCalledTimes(MAX_PAGES_GCAL);
  });

  it("missing credentials are an auth ParseError", async () => {
    getCalendarService.mockImplementationOnce(() => {
      throw new Error("Missing required env var(s) for Google auth: GOOGLE_REFRESH_TOKEN");
    });
    await expect(COLLECTORS["iffy-books"]!("2026-10-12", "2026-10-18")).rejects.toThrow(
      new ParseError("Google Calendar auth failed: Missing required env var(s) for Google auth: GOOGLE_REFRESH_TOKEN"),
    );
  });

  it("throws when the first page fails (the Python wrote an empty file)", async () => {
    listEvents.mockRejectedValueOnce(new Error("404 Not Found"));
    await expect(COLLECTORS["iffy-books"]!("2026-10-12", "2026-10-18")).rejects.toThrow(/every request failed \(1 attempted\)/);
  });
});

describe("buildOutput", () => {
  it("has the source file shape", () => {
    const output = buildOutput("Do215", []);
    expect(Object.keys(output)).toEqual(["source", "collected_at", "events"]);
    // Python's datetime.now(UTC).isoformat(), microseconds included.
    expect(output.collected_at).toMatch(/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{6}\+00:00$/);
    expect(Math.abs(Date.parse(output.collected_at) - Date.now())).toBeLessThan(5000);
  });
});

describe("utcTimestamp", () => {
  it("is Python's isoformat, microseconds included, on the Date clock", () => {
    const before = Date.now();
    const stamp = utcTimestamp();
    expect(stamp).toMatch(/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{6}\+00:00$/);
    expect(Date.parse(stamp)).toBeGreaterThanOrEqual(before - 1);
    expect(Date.parse(stamp)).toBeLessThanOrEqual(Date.now());
  });
});

describe("CLI", () => {
  const dir = mkdtempSync(join(tmpdir(), "collect-source-"));
  const args = (out: string, start = "2026-10-12", end = "2026-10-12"): string[] =>
    ["do215", "--source-name", "Do215", "--week-start", start, "--week-end", end, "--out", out];

  beforeEach(() => {
    vi.spyOn(console, "error").mockImplementation(() => undefined);
  });

  it("writes the source file and warns about a partial failure", async () => {
    const base = "https://do215.com/events/2026/10/12/__data.json";
    serve({ [base]: dayPagePayload([do215Event(1, "2026-10-12")], 2), [`${base}?page=2`]: new Error("reset") });
    const out = join(dir, "partial.json");
    expect(await run(args(out))).toBe(0);
    const written = JSON.parse(readFileSync(out, "utf8")) as { source: string; events: unknown[] };
    expect(written.source).toBe("Do215");
    expect(written.events).toHaveLength(1);
    expect(vi.mocked(console.error).mock.calls.flat().join("\n")).toContain("WARNING: 1 request(s) failed during collection");
  });

  it("exits 1 and writes nothing when every request failed", async () => {
    serve({ "https://do215.com/events/2026/10/12/__data.json": new Error("down") });
    const out = join(dir, "failed.json");
    expect(await run(args(out))).toBe(1);
    expect(existsSync(out)).toBe(false);
  });

  it("exits 2 on bad arguments, an impossible date, or an inverted window", async () => {
    const out = join(dir, "never.json");
    expect(await run(["do215", "--bogus", "x"])).toBe(2);
    expect(await run(["nope", ...args(out).slice(1)])).toBe(2);
    expect(await run(args(out, "2026-02-30", "2026-03-01"))).toBe(2);
    expect(await run(args(out, "2026-10-18", "2026-10-12"))).toBe(2);
    expect(vi.mocked(get)).not.toHaveBeenCalled();
    expect(existsSync(out)).toBe(false);
  });
});
