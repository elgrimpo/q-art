import acquisitionPages from "./acquisition-pages.json";
import useCases from "./use-cases.json";

export const CONSENT_COOKIE = "qart_analytics_consent";
export const ENTRY_COOKIE = "qart_acquisition_entry";

const publicPages = new Set(acquisitionPages);
const useCasePaths = new Set(useCases.map(({ slug }) => `/use-cases/${slug}`));
const utmKeys = ["utm_source", "utm_medium", "utm_campaign", "utm_content", "utm_term"];
const clickKeys = ["gclid", "dclid", "gbraid", "wbraid", "msclkid", "fbclid", "ttclid", "twclid", "li_fat_id", "rdt_cid", "epik"];
const hostnamePattern = /^(?=.{1,253}$)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}$/;
const GOOGLE_ANDROID_APP = "com.google.android.googlequicksearchbox";
const channels = new Set(["campaign", "organic_search", "ai_referral", "social", "other_referral", "direct", "unknown"]);
const matchesHost = (host, sites) => sites.some(site => host === site || host.endsWith(`.${site}`));

export function creatorUseCase(pathname) {
  return useCasePaths.has(pathname) ? pathname.slice("/use-cases/".length) : undefined;
}

export function creatorPage(pathname) {
  if (publicPages.has(pathname) || useCasePaths.has(pathname)) return pathname;
  if (pathname?.startsWith("/styles/")) return "/styles/[slug]";
  if (pathname?.startsWith("/images/")) return "/images/[id]";
  return "other";
}

export function campaignSlug(value) {
  if (typeof value !== "string") return undefined;
  return /^[a-z][a-z0-9]*(?:[-_][a-z0-9]+)*$/i.test(value) && value.length <= 48
    ? value.toLowerCase()
    : undefined;
}

export function unknownAcquisition(pathname) {
  return { landing_path: creatorPage(pathname), channel: "unknown", status: "incomplete" };
}

export function acquisitionFromEntry(url, referrer, { navigationKnown, directConfirmed, continuation = false }) {
  const unknown = unknownAcquisition(url.pathname);
  let referrerHost = "";
  if (referrer) {
    try {
      const ref = new URL(referrer);
      referrerHost = ref.hostname.replace(/\.$/, "");
      const knownSearchApp = ref.protocol === "android-app:" && referrerHost === GOOGLE_ANDROID_APP;
      if (!knownSearchApp && !["http:", "https:"].includes(ref.protocol)) return unknown;
    } catch {
      return unknown;
    }
  }

  if (!navigationKnown || continuation || matchesHost(referrerHost, [
    url.hostname, "qr-ai.co", "stripe.com", "accounts.google.com",
  ])) return unknown;
  if (referrerHost && !hostnamePattern.test(referrerHost)) return unknown;

  const tags = {};
  for (const key of utmKeys) {
    const value = campaignSlug(url.searchParams.get(key));
    if (value) tags[key] = value;
  }
  const clickIdPresent = clickKeys.some(key => Boolean(url.searchParams.get(key)));
  const hasUnsupportedTag = utmKeys.some(key => url.searchParams.has(key) && !tags[key]);
  let channel = "unknown";
  if (tags.utm_source || tags.utm_medium || tags.utm_campaign || clickIdPresent) channel = "campaign";
  else if (matchesHost(referrerHost, [
    "chatgpt.com", "chat.openai.com", "perplexity.ai", "claude.ai", "gemini.google.com",
    "copilot.microsoft.com", "poe.com", "you.com",
  ])) channel = "ai_referral";
  else if (
    referrerHost === GOOGLE_ANDROID_APP ||
    matchesHost(referrerHost, ["bing.com", "duckduckgo.com", "search.yahoo.com", "search.brave.com", "ecosia.org", "baidu.com", "yandex.com", "yandex.ru"]) ||
    /^(?:www\.)?google\.(?:com|[a-z]{2}|(?:com|co)\.[a-z]{2})$/.test(referrerHost)
  ) channel = "organic_search";
  else if (matchesHost(referrerHost, [
    "facebook.com", "instagram.com", "linkedin.com", "t.co", "x.com", "twitter.com",
    "reddit.com", "tiktok.com", "pinterest.com", "youtube.com", "bsky.app",
  ])) channel = "social";
  else if (referrerHost) channel = "other_referral";
  else if (directConfirmed && !hasUnsupportedTag && !Object.keys(tags).length) channel = "direct";

  return {
    ...unknown,
    channel,
    status: channel === "unknown" ? "incomplete" : "complete",
    ...(referrerHost && { external_domain: referrerHost }),
    ...tags,
    click_id_present: clickIdPresent,
  };
}

export function sanitizeAcquisition(value) {
  if (!value || !channels.has(value.channel) || typeof value.landing_path !== "string") return null;
  const snapshot = {
    landing_path: creatorPage(value.landing_path),
    channel: value.channel,
    status: value.channel === "unknown" ? "incomplete" : "complete",
  };
  if (typeof value.external_domain === "string" && hostnamePattern.test(value.external_domain) &&
      !matchesHost(value.external_domain, ["qr-ai.co", "stripe.com", "accounts.google.com"])) {
    snapshot.external_domain = value.external_domain;
  }
  for (const key of utmKeys) {
    const tag = campaignSlug(value[key]);
    if (tag) snapshot[key] = tag;
  }
  if (typeof value.click_id_present === "boolean") snapshot.click_id_present = value.click_id_present;
  return snapshot;
}
