// collectWeek's real SOURCES against a mocked fetch: pages are parsed whole.
// Same case as test_collect_week.py's
// test_collect_simple_parses_a_page_longer_than_200k_chars.

import { readFileSync } from "node:fs";
import { join } from "node:path";

import { Response } from "undici";
import { expect, it, vi } from "vitest";

import { SOURCES } from "./collectWeek.js";
import { get } from "./lib/http.js";

vi.mock("./lib/http.js", async (importActual) => ({ ...(await importActual<object>()), get: vi.fn() }));

it("parses a page longer than 200,000 characters", async () => {
  // cinéSPEAK's first event sat ~268,000 characters in on 2026-12-25; a
  // 200,000-character cap (the Python's until then) left the parser nothing.
  const capture = readFileSync(join(import.meta.dirname, "..", "tests", "fixtures", "parse_events", "cinespeak-2026-12-25.html"), "utf8");
  vi.mocked(get).mockResolvedValue(new Response(`<!--${"x".repeat(300_000)}-->${capture}`));
  const cinespeak = SOURCES.find((s) => s.stem === "cinespeak");
  const { events } = (await cinespeak?.collect("2027-01-11", "2027-01-17")) ?? { events: [] };
  expect(events.map((e) => e.date)).toEqual(["2027-01-12"]);
  expect(get).toHaveBeenCalledWith("https://cinespeak.org/cinema/");
});
