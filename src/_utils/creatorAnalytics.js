import * as amplitude from "@amplitude/analytics-browser";
import { useStore } from "../store";
import { acquisitionContext } from "./acquisition";
import { creatorPage, creatorUseCase } from "./acquisitionRules";

export { creatorPage, creatorUseCase };

const ENTRY_PAGE_KEY = "qart_creator_entry_page";
export const INTERNAL_FLAG_KEY = "qart_is_internal";
const INTERNAL_EMAILS = ["biedermann.chris@gmail.com", "christopherpeterman812@gmail.com"];

export function isInternalCreator(user) {
  return Boolean(user && !user.is_guest && (user.is_admin || INTERNAL_EMAILS.includes(user.email)));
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
  if (isInternalCreator(useStore.getState().user)) return "internal";
  try {
    const tag = new URLSearchParams(window.location.search).get("internal");
    if (tag === "1" || (tag !== "0" && localStorage.getItem(INTERNAL_FLAG_KEY) === "true")) return "internal";
  } catch {
    // The signed-in Amplitude is_internal property also identifies staff.
  }
  return "production";
}

export function creatorGenerationContext(entryPoint, retryOf) {
  const acquisition = acquisitionContext();
  if (!acquisition) return undefined;
  const slug = new URLSearchParams(window.location.search).get("use_case");
  const presetPage = `/use-cases/${slug}`;
  return {
    device_id: amplitude.getDeviceId?.(),
    session_id: acquisition.sessionId,
    acquisition: acquisition.properties,
    entry_page: creatorUseCase(presetPage) ? presetPage : creatorEntryPage(),
    entry_point: entryPoint,
    retry_of: retryOf,
    traffic_type: creatorTrafficType(),
  };
}

export function trackCreatorEvent(name, properties, options) {
  const acquisition = acquisitionContext();
  if (!acquisition) return;
  const useCase = creatorUseCase(properties?.entry_page);
  const eventProperties = {
    traffic_type: creatorTrafficType(),
    ...(useCase && { use_case: useCase }),
    ...properties,
    ...acquisition.properties,
  };
  return amplitude.track(name, eventProperties, { ...options, session_id: acquisition.sessionId });
}

export function creatorImageProperties(image) {
  return {
    imageId: image._id,
    ...(image.generation_job_id && { job_id: image.generation_job_id }),
    ...(creatorUseCase(image.generation_entry_page) && { entry_page: image.generation_entry_page }),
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
