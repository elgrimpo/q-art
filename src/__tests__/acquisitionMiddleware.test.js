/** @jest-environment node */
import { NextRequest } from "next/server";
import { middleware } from "../middleware";
import { ENTRY_COOKIE } from "../_utils/acquisitionRules";

jest.mock("next-auth/jwt", () => ({ getToken: jest.fn().mockResolvedValue(null) }));

const request = (path, headers = {}) => new NextRequest(`https://www.qr-ai.co${path}`, {
  headers: { "sec-fetch-mode": "navigate", "sec-fetch-site": "cross-site", ...headers },
});

test("carries only sanitized acquisition through the permanent and guest redirects", async () => {
  const cookie = "qart_analytics_consent=granted";
  const root = await middleware(request("/?utm_source=newsletter&gclid=secret-id", {
    cookie, referer: "https://www.aocr.org/private?token=secret",
  }));
  expect(root.status).toBe(308);
  expect(root.headers.get("location")).toBe("https://www.qr-ai.co/generate?utm_source=newsletter&gclid=secret-id");
  const stored = root.cookies.get(ENTRY_COOKIE).value;
  expect(JSON.parse(stored)).toEqual({
    destination: "/generate",
    snapshot: {
      landing_path: "/", channel: "campaign", status: "complete",
      external_domain: "www.aocr.org", utm_source: "newsletter", click_id_present: true,
    },
  });
  const guest = await middleware(request("/generate?utm_source=newsletter", {
    cookie: `${cookie}; ${ENTRY_COOKIE}=${encodeURIComponent(stored)}`,
  }));
  expect(guest.status).toBe(307);
  expect(new URL(guest.headers.get("location")).pathname).toBe("/api/auth/signin");
  expect(guest.cookies.has(ENTRY_COOKIE)).toBe(false);
});

test("captures an untagged protected entry only with consent and a top-level navigation", async () => {
  const granted = { cookie: "qart_analytics_consent=granted", "sec-fetch-site": "none" };
  const response = await middleware(request("/generate", granted));
  expect(JSON.parse(response.cookies.get(ENTRY_COOKIE).value).snapshot.channel).toBe("direct");
  expect((await middleware(request("/generate"))).cookies.has(ENTRY_COOKIE)).toBe(false);
  expect((await middleware(request("/generate", { ...granted, "sec-fetch-mode": "cors" }))).cookies.has(ENTRY_COOKIE)).toBe(false);
});
