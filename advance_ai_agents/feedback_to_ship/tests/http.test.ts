import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { HttpError, requestJson, retryDelayMs } from "../src/lib/http";

function fakeFetch(responses: (() => Response)[]): { fetchImpl: typeof fetch; calls: () => number } {
  let calls = 0;
  const fetchImpl = (async () => {
    const next = responses[Math.min(calls, responses.length - 1)];
    calls++;
    if (!next) {
      throw new Error("no response configured");
    }
    return next();
  }) as typeof fetch;
  return { fetchImpl, calls: () => calls };
}

const noSleep = async () => {};

describe("requestJson", () => {
  it("retries 429 and 5xx, then returns the body", async () => {
    const { fetchImpl, calls } = fakeFetch([
      () => new Response("slow down", { status: 429, headers: { "retry-after": "0" } }),
      () => new Response("oops", { status: 502 }),
      () => Response.json({ ok: true }),
    ]);
    const { data } = await requestJson<{ ok: boolean }>("https://api.example.com/x", {
      fetchImpl,
      sleep: noSleep,
    });
    assert.deepEqual(data, { ok: true });
    assert.equal(calls(), 3);
  });

  it("does not retry client errors and hides the query string", async () => {
    const { fetchImpl, calls } = fakeFetch([() => new Response("nope", { status: 404 })]);
    await assert.rejects(
      requestJson("https://api.example.com/x?token=secret", { fetchImpl, sleep: noSleep }),
      (error: unknown) => {
        assert.ok(error instanceof HttpError);
        assert.equal(error.status, 404);
        assert.ok(!error.message.includes("secret"));
        return true;
      },
    );
    assert.equal(calls(), 1);
  });

  it("gives up after the retry limit", async () => {
    const { fetchImpl, calls } = fakeFetch([() => new Response("down", { status: 503 })]);
    await assert.rejects(
      requestJson("https://api.example.com/x", { fetchImpl, sleep: noSleep, maxRetries: 2 }),
    );
    assert.equal(calls(), 3);
  });

  it("retries network errors", async () => {
    let calls = 0;
    const fetchImpl = (async () => {
      calls++;
      if (calls === 1) {
        throw new TypeError("fetch failed");
      }
      return Response.json([1]);
    }) as typeof fetch;
    const { data } = await requestJson<number[]>("https://api.example.com/x", { fetchImpl, sleep: noSleep });
    assert.deepEqual(data, [1]);
  });
});

describe("retryDelayMs", () => {
  it("honours Retry-After seconds and caps the wait", () => {
    assert.equal(retryDelayMs(new Headers({ "retry-after": "2" }), 0), 2000);
    assert.equal(retryDelayMs(new Headers({ "retry-after": "999" }), 0), 30_000);
  });

  it("falls back to exponential backoff", () => {
    assert.equal(retryDelayMs(new Headers(), 0), 500);
    assert.equal(retryDelayMs(new Headers(), 2), 2000);
  });
});
