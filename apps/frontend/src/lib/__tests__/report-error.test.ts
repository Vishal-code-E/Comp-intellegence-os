import { afterEach, beforeEach, expect, it, vi } from "vitest";

const send = vi.fn(() => Promise.resolve(new Response(null, { status: 204 })));
let reportError: typeof import("../report-error").reportError;
let ApiError: typeof import("../api/client").ApiError;

beforeEach(async () => {
  vi.resetModules(); // the per-page-load limit starts fresh
  send.mockClear();
  vi.stubGlobal("fetch", send);
  ({ reportError } = await import("../report-error"));
  ({ ApiError } = await import("../api/client"));
  window.history.replaceState(null, "", "/invites/accept?token=secret");
});
afterEach(() => vi.unstubAllGlobals());

const body = (call = 0) => JSON.parse((send.mock.calls[call] as unknown as [string, RequestInit])[1].body as string);

it("sends the error with the path but not the query string", () => {
  reportError(new TypeError("x is undefined"), "render");
  expect(body()).toMatchObject({ kind: "render", message: "TypeError: x is undefined", path: "/invites/accept" });
  expect(JSON.stringify(body())).not.toContain("secret");
});

it("skips API answers, aborted requests and browser noise", () => {
  reportError(new ApiError(500, "internal_error", "oops", "r1"), "promise");
  reportError(new DOMException("stopped", "AbortError"), "promise");
  reportError("ResizeObserver loop completed with undelivered notifications.", "script");
  expect(send).not.toHaveBeenCalled();
});

it("reports each message once and at most five per page load", () => {
  reportError(new Error("same"), "script");
  reportError(new Error("same"), "script");
  expect(send).toHaveBeenCalledTimes(1);
  for (let i = 0; i < 10; i++) reportError(new Error(`e${i}`), "script");
  expect(send).toHaveBeenCalledTimes(5);
});

it("never throws, whatever was thrown", () => {
  send.mockImplementationOnce(() => { throw new Error("blocked"); });
  expect(() => reportError(undefined, "promise")).not.toThrow();
  expect(() => reportError(null, "promise")).not.toThrow();
});
