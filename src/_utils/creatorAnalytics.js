import * as amplitude from "@amplitude/analytics-browser";
import useCases from "./use-cases.json";

const ENTRY_PAGE_KEY = "qart_creator_entry_page";
const INTERNAL_FLAG_KEY = "qart_is_internal";
const PUBLIC_PAGES = new Set(["/", "/generate", "/styles", "/mycodes", "/explore", "/how-it-works", "/faq"]);

const useCasePaths = new Set(useCases.map(({ slug }) => `/use-cases/${slug}`));

export function creatorUseCase(pathname) {
  return useCasePaths.has(pathname) ? pathname.slice("/use-cases/".length) : undefined;
}

export function creatorPage(pathname) {
  if (PUBLIC_PAGES.has(pathname) || useCasePaths.has(pathname)) return pathname;
  if (pathname?.startsWith("/styles/")) return "/styles/[slug]";
  if (pathname?.startsWith("/images/")) return "/images/[id]";
  return "other";
}

export function creatorEntryPage() {
  if (typeof window === "undefined") return "other";
  const page = creatorPage(window.location.pathname);
  try {
    const entry = sessionStorage.getItem(ENTRY_PAGE_KEY);
    if (entry) return entry;
    sessionStorage.setItem(ENTRY_PAGE_KEY, page);
  } catch {
    // Use this route when session storage is unavailable.
  }
  return page;
}

export function creatorTrafficType() {
  if (typeof window === "undefined") return "unknown";
  if (!["www.qr-ai.co", "qr-ai.co"].includes(window.location.hostname)) return "test";
  try {
    const tag = new URLSearchParams(window.location.search).get("internal");
    if (tag === "1" || (tag !== "0" && localStorage.getItem(INTERNAL_FLAG_KEY) === "true")) return "internal";
  } catch {
    // The signed-in Amplitude is_internal property also identifies staff.
  }
  return "production";
}

export function creatorGenerationContext(entryPoint, retryOf) {
  const slug = typeof window === "undefined" ? null : new URLSearchParams(window.location.search).get("use_case");
  const presetPage = `/use-cases/${slug}`;
  return {
    device_id: amplitude.getDeviceId?.(),
    entry_page: useCasePaths.has(presetPage) ? presetPage : creatorEntryPage(),
    entry_point: entryPoint,
    retry_of: retryOf,
    traffic_type: creatorTrafficType(),
  };
}

export function trackCreatorEvent(name, properties, options) {
  const useCase = creatorUseCase(properties?.entry_page);
  const eventProperties = {
    traffic_type: creatorTrafficType(),
    ...(useCase && { use_case: useCase }),
    ...properties,
  };
  if (options) return amplitude.track(name, eventProperties, options);
  return amplitude.track(name, eventProperties);
}

export function creatorImageProperties(image) {
  return {
    imageId: image._id,
    ...(image.generation_job_id && { job_id: image.generation_job_id }),
    ...(useCasePaths.has(image.generation_entry_page) && { entry_page: image.generation_entry_page }),
  };
}

export function scoreBand(score) {
  if (!Number.isFinite(score)) return "unavailable";
  if (score >= 90) return "excellent";
  if (score >= 80) return "good";
  if (score >= 70) return "fair";
  if (score >= 40) return "poor";
  return "unscannable";
}
