// Tests for fetchRaw.ts and lib/http.ts, against real local servers (lib/testServers.ts).

import { Response, errors } from "undici";
import { afterAll, afterEach, beforeAll, describe, expect, it } from "vitest";

import { fetchRaw } from "./fetchRaw.js";
import { type GetDeps, HttpError, RateLimitedError, TimeBudgetError, configuredProxy, get, readText, truncate, withTimeBudget } from "./lib/http.js";
import { type ProxyServer, type StaticServer, setProxyEnv, startProxy, startStaticServer } from "./lib/testServers.js";

const SAMPLE = JSON.stringify({ events: [{ title: "Sample Event" }] }, null, 2);

let server: StaticServer;
let proxy: ProxyServer;
let restoreEnv: () => void = () => undefined;

beforeAll(async () => {
  server = await startStaticServer({
    "/sample.json": { body: SAMPLE, type: "application/json" },
    "/latin1.html": { body: Buffer.from("<p>Caf\xe9</p>", "latin1"), type: "text/html; charset=ISO-8859-1" },
    "/no-charset.html": { body: "<p>Café — ✓</p>", type: "text/html" },
    "/unknown-charset.html": { body: "<p>Café</p>", type: "text/html; charset=x-not-real" },
  });
  proxy = await startProxy();
});

afterAll(async () => {
  await Promise.all([server.close(), proxy.close()]);
});

afterEach(() => {
  restoreEnv();
  proxy.carried.length = 0;
});

describe("fetchRaw", () => {
  it("returns the full body", async () => {
    restoreEnv = setProxyEnv();
    expect(await fetchRaw(`${server.url}/sample.json`, 10_000)).toBe(SAMPLE);
  });

  it("truncates over the limit with a marker", async () => {
    restoreEnv = setProxyEnv();
    const text = await fetchRaw(`${server.url}/sample.json`, 20);
    expect(text).toBe(`${SAMPLE.slice(0, 20)}\n\n[... truncated at 20 chars ...]`);
  });

  it("throws HttpError on a non-2xx status", async () => {
    restoreEnv = setProxyEnv();
    const error = await fetchRaw(`${server.url}/missing.json`).catch((err: unknown) => err);
    expect(error).toBeInstanceOf(HttpError);
    expect((error as HttpError).status).toBe(404);
  });


  it("decodes with the Content-Type charset, else UTF-8", async () => {
    restoreEnv = setProxyEnv();
    expect(await fetchRaw(`${server.url}/latin1.html`)).toBe("<p>Café</p>");
    // requests would have read this one as ISO-8859-1 (mojibake).
    expect(await fetchRaw(`${server.url}/no-charset.html`)).toBe("<p>Café — ✓</p>");
    expect(await fetchRaw(`${server.url}/unknown-charset.html`)).toBe("<p>Café</p>");
  });
});

describe("proxy handling", () => {
  it("goes direct when no proxy is configured", async () => {
    restoreEnv = setProxyEnv();
    expect(configuredProxy()).toBeUndefined();
    await fetchRaw(`${server.url}/sample.json`);
    expect(proxy.carried).toEqual([]);
  });

  it("sends http:// and https:// alike through the first proxy variable set", async () => {
    // The sandbox case: only HTTPS_PROXY is set.
    restoreEnv = setProxyEnv({ HTTPS_PROXY: proxy.url });
    expect(configuredProxy()).toBe(proxy.url);
    expect(await fetchRaw(`${server.url}/sample.json`)).toBe(SAMPLE);
    expect(proxy.carried).toEqual([`GET ${server.url}/sample.json`]);
  });

  it("honours NO_PROXY", async () => {
    restoreEnv = setProxyEnv({ HTTPS_PROXY: proxy.url, NO_PROXY: "localhost,127.0.0.1" });
    await fetchRaw(`${server.url}/sample.json`);
    expect(proxy.carried).toEqual([]);
  });

  it("detects each proxy variable", () => {
    for (const name of ["HTTPS_PROXY", "https_proxy", "HTTP_PROXY", "http_proxy"]) {
      restoreEnv = setProxyEnv({ [name]: "http://127.0.0.1:8080" });
      expect(configuredProxy(), name).toBe("http://127.0.0.1:8080");
      restoreEnv();
    }
  });
});

describe("get's retries", () => {
  // undici reports a timeout or refused connection as TypeError("fetch failed", { cause }).
  const timeout = (): TypeError => new TypeError("fetch failed", { cause: new errors.HeadersTimeoutError() });
  const status = (code: number, headers: Record<string, string> = {}): Response => new Response("", { status: code, headers });

  /** A fake request that plays `outcomes` in order, plus the URLs it saw and the sleeps asked for. */
  function scripted(...outcomes: (Response | Error)[]): { calls: string[]; sleeps: number[]; deps: GetDeps } {
    const calls: string[] = [];
    const sleeps: number[] = [];
    const deps: GetDeps = {
      request: (url) => {
        calls.push(url);
        const next = outcomes.shift() ?? new Response("ok");
        return next instanceof Error ? Promise.reject(next) : Promise.resolve(next);
      },
      sleep: (ms) => {
        sleeps.push(ms);
        return Promise.resolve();
      },
    };
    return { calls, sleeps, deps };
  }

  it("succeeds after a timeout", async () => {
    const { calls, sleeps, deps } = scripted(timeout());
    expect(await (await get("https://x/", deps)).text()).toBe("ok");
    expect(calls).toHaveLength(2);
    expect(sleeps).toEqual([1000]);
  });

  it("succeeds after a 429, honouring a short Retry-After", async () => {
    const { calls, sleeps, deps } = scripted(status(429, { "Retry-After": "5" }));
    expect((await get("https://x/", deps)).status).toBe(200);
    expect(calls).toHaveLength(2);
    expect(sleeps).toEqual([5000]);
  });

  it("gives up after 3 attempts with the last error, backing off 1s then 2s", async () => {
    const http = scripted(status(503), status(502), status(500));
    const error = await get("https://x/", http.deps).catch((err: unknown) => err);
    expect((error as HttpError).status).toBe(500);
    expect(http.calls).toHaveLength(3);
    expect(http.sleeps).toEqual([1000, 2000]);

    const net = scripted(timeout(), timeout(), timeout());
    await expect(get("https://x/", net.deps)).rejects.toThrow("fetch failed");
    expect(net.sleeps).toEqual([1000, 2000]);
  });

  it("never retries a 404", async () => {
    const { calls, sleeps, deps } = scripted(status(404));
    const error = await get("https://x/", deps).catch((err: unknown) => err);
    expect(error).toBeInstanceOf(HttpError);
    expect(calls).toHaveLength(1);
    expect(sleeps).toEqual([]);
  });

  it("fails at once on a Retry-After over the 30s cap", async () => {
    const { calls, sleeps, deps } = scripted(status(429, { "Retry-After": "120" }));
    await expect(get("https://x/", deps)).rejects.toThrow(RateLimitedError);
    expect(calls).toHaveLength(1);
    expect(sleeps).toEqual([]);
  });

  it("reads an HTTP-date Retry-After", async () => {
    const later = new Date(Date.now() + 3600_000).toUTCString();
    await expect(get("https://x/", scripted(status(503, { "Retry-After": later })).deps)).rejects.toThrow(RateLimitedError);
  });

  it("retries a body that breaks off halfway", async () => {
    const broken = new Response(
      new ReadableStream({
        start(controller): void {
          controller.enqueue(new TextEncoder().encode("half"));
          controller.error(new TypeError("terminated"));
        },
      }),
    );
    const whole = new Response("whole ✓", { headers: { "Content-Type": "text/plain; charset=utf-8" } });
    const { calls, sleeps, deps } = scripted(broken, whole);
    expect(await readText(await get("https://x/", deps))).toBe("whole ✓");
    expect(calls).toHaveLength(2);
    expect(sleeps).toEqual([1000]);
  });

  it("stops asking once the source's time budget is spent", async () => {
    const { calls, deps } = scripted();
    await withTimeBudget(60_000, () => get("https://x/", deps));
    await expect(withTimeBudget(0, () => get("https://x/", deps))).rejects.toThrow(TimeBudgetError);
    expect(calls).toHaveLength(1);
  });

  it("cuts off a request still running when the budget ends, without another attempt", async () => {
    let calls = 0;
    const request: GetDeps["request"] = (_url, init) => {
      calls++;
      return new Promise((_resolve, reject) => {
        init.signal?.addEventListener("abort", () => {
          reject(new Error("aborted"));
        });
      });
    };
    const keepAlive = setTimeout(() => undefined, 5_000); // AbortSignal.timeout doesn't hold the loop open
    await expect(withTimeBudget(20, () => get("https://x/", { request, sleep: () => Promise.resolve() }))).rejects.toThrow(TimeBudgetError);
    clearTimeout(keepAlive);
    expect(calls).toBe(1);
  });

  it("throws for an unreachable host once retries are spent", async () => {
    restoreEnv = setProxyEnv();
    const sleeps: number[] = [];
    const sleep = (ms: number): Promise<void> => {
      sleeps.push(ms);
      return Promise.resolve();
    };
    await expect(get("https://this-domain-should-not-resolve.invalid/", { sleep })).rejects.toThrow();
    expect(sleeps).toEqual([1000, 2000]);
  });
});

describe("truncate", () => {
  it("leaves short text alone", () => {
    expect(truncate("abc", 3)).toBe("abc");
  });

  it("never splits a surrogate pair", () => {
    expect(truncate("a🎸b", 2)).toBe("a\n\n[... truncated at 2 chars ...]");
  });
});
