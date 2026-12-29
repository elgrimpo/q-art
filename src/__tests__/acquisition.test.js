/**
 * @jest-environment-options {"url": "https://www.qr-ai.co/"}
 */
import { acquisitionFromEntry } from "../_utils/acquisitionRules";
import { creatorTrafficType } from "../_utils/creatorAnalytics";
import { useStore } from "../store";

const capture = (path, referrer = "", options = {}) => acquisitionFromEntry(
  new URL(path, "https://www.qr-ai.co"), referrer, {
    navigationKnown: true, directConfirmed: true, ...options,
  },
);

test.each([
  ["", "direct"],
  ["https://www.google.com.tr/search?q=private", "organic_search"],
  ["android-app://com.google.android.googlequicksearchbox/private", "organic_search"],
  ["android-app://app.unknown.example/private", "unknown"],
  ["https://gemini.google.com/app/private", "ai_referral"],
  ["https://old.reddit.com/r/private", "social"],
  ["https://www.aocr.org/private", "other_referral"],
  ["https://evil-google.com/private", "other_referral"],
  ["https://qr-ai.co/generate", "unknown"],
  ["https://accounts.google.com/signin", "unknown"],
  ["https://checkout.stripe.com/private", "unknown"],
])("classifies a navigation from %s as %s", (referrer, channel) => {
  const snapshot = capture("/images/private-id?website=https://private.example", referrer);
  expect(snapshot.channel).toBe(channel);
  expect(snapshot.landing_path).toBe("/images/[id]");
  expect(JSON.stringify(snapshot)).not.toMatch(/private/);
});

test("keeps allowlisted campaign slugs and click ID presence", () => {
  expect(capture(
    "/generate?utm_source=Newsletter&utm_medium=email&utm_campaign=Winter_Launch&utm_term=private%40example.com&gclid=opaque-id&prompt=private",
    "https://www.google.com/search?q=private",
  )).toEqual({
    landing_path: "/generate", channel: "campaign", status: "complete",
    external_domain: "www.google.com", utm_source: "newsletter", utm_medium: "email",
    utm_campaign: "winter_launch", click_id_present: true,
  });
});

test("treats missing context or malformed campaign tags as incomplete", () => {
  expect(capture("/generate", "", { directConfirmed: false }).channel).toBe("unknown");
  expect(capture("/generate?utm_source=https://private.test").channel).toBe("unknown");
  expect(capture("/generate?utm_source=test", "https://qr-ai.co/").channel).toBe("unknown");
});

test("production page views can distinguish an internal browser or staff account", () => {
  window.history.replaceState({}, "", "/generate");
  expect(creatorTrafficType()).toBe("production");
  localStorage.setItem("qart_is_internal", "true");
  expect(creatorTrafficType()).toBe("internal");
  window.history.replaceState({}, "", "/generate?internal=0");
  expect(creatorTrafficType()).toBe("production");
  useStore.setState({ user: { is_admin: true } });
  expect(creatorTrafficType()).toBe("internal");
  useStore.setState({ user: {} });
  localStorage.removeItem("qart_is_internal");
});

describe("consented acquisition", () => {
  let navigation;
  let referrer;
  let browser;

  function loadDocument(path, source = "") {
    window.history.replaceState({}, "", path);
    navigation = { name: window.location.href, type: "navigate", redirectCount: 0 };
    referrer = source;
    jest.isolateModules(() => { browser = require("../_utils/acquisition"); });
  }

  beforeEach(() => {
    localStorage.clear();
    document.cookie = "qart_analytics_consent=; Path=/; Max-Age=0";
    document.cookie = "qart_acquisition_entry=; Path=/; Max-Age=0";
    Object.defineProperty(performance, "getEntriesByType", { configurable: true, value: () => [navigation] });
    Object.defineProperty(document, "referrer", { configurable: true, get: () => referrer });
  });

  test("does not capture before consent and can capture the same observed landing after a delay", () => {
    loadDocument("/pricing?utm_source=newsletter");
    expect(browser.acquisitionContext()).toBeUndefined();
    expect(localStorage.length).toBe(0);
    browser.setConsent(true);
    expect(browser.acquisitionContext().properties).toMatchObject({
      first_touch_channel: "campaign", first_touch_landing_path: "/pricing",
      session_utm_source: "newsletter",
    });
  });

  test("consent after internal navigation uses Unknown and retains the sanitized original path", () => {
    loadDocument("/pricing", "https://www.google.com/search?q=private");
    window.history.pushState({}, "", "/generate?utm_source=internal");
    browser.setConsent(true);
    const acquisition = browser.acquisitionContext();
    expect(acquisition.properties).toEqual({
      first_touch_channel: "unknown", first_touch_status: "incomplete", first_touch_landing_path: "/pricing",
      session_channel: "unknown", session_status: "incomplete", session_landing_path: "/pricing",
    });
    browser.setConsent(false);
    expect(browser.acquisitionContext()).toBeUndefined();
    expect(localStorage.length).toBe(0);
  });

  test("keeps first touch across self-referrals and gives a returning source its own session", () => {
    loadDocument("/pricing", "https://www.google.com/search?q=private");
    browser.setConsent(true);
    const first = browser.acquisitionContext(1_800_000_000_000);
    loadDocument("/generate?utm_source=internal", "https://www.qr-ai.co/pricing");
    expect(browser.acquisitionContext(1_800_000_001_000)).toEqual(first);
    loadDocument("/faq", "https://www.aocr.org/private");
    const returning = browser.acquisitionContext(1_800_000_002_000);
    expect(returning.sessionId).not.toBe(first.sessionId);
    expect(returning.properties).toMatchObject({
      first_touch_channel: "organic_search", first_touch_landing_path: "/pricing",
      session_channel: "other_referral", session_external_domain: "www.aocr.org", session_landing_path: "/faq",
    });
    loadDocument("/images/abc?stripe_session_id=secret", "https://checkout.stripe.com/private");
    expect(browser.acquisitionContext(1_800_000_003_000)).toEqual(returning);
    expect(browser.acquisitionContext(1_800_002_000_000).properties.session_channel).toBe("unknown");
  });

  test("consumes the edge snapshot on the destination only", () => {
    loadDocument("/api/auth/signin?anonymous=true");
    browser.setConsent(true);
    const handoff = JSON.stringify({
      destination: "/generate", snapshot: capture("/?utm_source=newsletter", "https://www.aocr.org/"),
    });
    document.cookie = `qart_acquisition_entry=${encodeURIComponent(handoff)}; Path=/`;
    expect(browser.acquisitionContext()).toBeUndefined();
    loadDocument("/generate", "https://www.qr-ai.co/api/auth/signin");
    expect(browser.acquisitionContext().properties).toMatchObject({
      first_touch_landing_path: "/", first_touch_channel: "campaign",
      session_external_domain: "www.aocr.org", session_utm_source: "newsletter",
    });
    expect(document.cookie).not.toContain("qart_acquisition_entry");
  });
});
