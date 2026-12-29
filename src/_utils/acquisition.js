import {
  CONSENT_COOKIE, ENTRY_COOKIE, acquisitionFromEntry, creatorPage, sanitizeAcquisition, unknownAcquisition,
} from "./acquisitionRules";

const FIRST_TOUCH = "qart_first_touch_v1";
const SESSION = "qart_acquisition_session_v1";
const SESSION_TIMEOUT = 30 * 60 * 1000;
let documentObserved = false;
let firstTouch;
let session;

function readCookie(name) {
  if (typeof document === "undefined") return undefined;
  return document.cookie.split("; ").find(cookie => cookie.startsWith(`${name}=`))?.slice(name.length + 1);
}

function writeCookie(name, value, maxAge) {
  const secure = window.location.protocol === "https:" ? "; Secure" : "";
  document.cookie = `${name}=${value}; Path=/; Max-Age=${maxAge}; SameSite=Lax${secure}`;
}

export function getConsent() {
  return readCookie(CONSENT_COOKIE);
}

export function setConsent(granted) {
  writeCookie(CONSENT_COOKIE, granted ? "granted" : "denied", 365 * 24 * 60 * 60);
  if (granted) return;
  firstTouch = undefined;
  session = undefined;
  documentObserved = true;
  writeCookie(ENTRY_COOKIE, "", 0);
  try {
    localStorage.removeItem(FIRST_TOUCH);
    localStorage.removeItem(SESSION);
    localStorage.removeItem("qrai_landing_variant");
  } catch {
    // Storage can be blocked independently of cookies.
  }
}

function readStored(key) {
  try {
    return JSON.parse(localStorage.getItem(key));
  } catch {
    return null;
  }
}

function saveStored(key, value) {
  try {
    localStorage.setItem(key, JSON.stringify(value));
  } catch {
    // In-memory capture still works within the document.
  }
}

function documentEntry() {
  const url = new URL(window.location.href);
  const raw = readCookie(ENTRY_COOKIE);
  if (raw) {
    try {
      const entry = JSON.parse(decodeURIComponent(raw));
      if (entry.destination === creatorPage(url.pathname)) {
        writeCookie(ENTRY_COOKIE, "", 0);
        const snapshot = sanitizeAcquisition(entry.snapshot);
        if (snapshot) return snapshot;
      }
    } catch {
      writeCookie(ENTRY_COOKIE, "", 0);
    }
  }

  const navigation = performance.getEntriesByType?.("navigation")[0];
  const initialUrl = navigation?.name && new URL(navigation.name);
  const sameLanding = initialUrl && initialUrl.pathname === url.pathname && initialUrl.search === url.search;
  const referrer = document.referrer;
  if (!sameLanding || navigation.type !== "navigate") return unknownAcquisition(initialUrl?.pathname || url.pathname);
  return acquisitionFromEntry(url, referrer, {
    navigationKnown: true,
    directConfirmed: navigation.redirectCount === 0,
    continuation: url.pathname.startsWith("/images/") &&
      (url.searchParams.has("stripe_session_id") || url.searchParams.get("canceled") === "true"),
  });
}

export function acquisitionContext(now = Date.now()) {
  if (getConsent() !== "granted" || window.location.pathname.startsWith("/api/auth/")) return undefined;
  const entry = documentObserved ? null : documentEntry();
  documentObserved = true;

  const stored = readStored(SESSION);
  const savedSession = stored && sanitizeAcquisition(stored.snapshot);
  if (savedSession && Number.isSafeInteger(stored.startedAt) && Number.isSafeInteger(stored.lastSeen) &&
      stored.startedAt <= stored.lastSeen && stored.lastSeen <= now && (!session || stored.lastSeen >= session.lastSeen)) {
    session = { ...stored, snapshot: savedSession };
  }

  const sourcedEntry = entry?.status === "complete" && entry.channel !== "direct";
  if (!session || now - session.lastSeen >= SESSION_TIMEOUT || sourcedEntry) {
    session = {
      startedAt: now,
      snapshot: entry ?? unknownAcquisition(window.location.pathname),
    };
  }
  session.lastSeen = now;
  saveStored(SESSION, session);

  firstTouch = sanitizeAcquisition(readStored(FIRST_TOUCH)) ?? firstTouch;
  if (!firstTouch) {
    firstTouch = entry ?? unknownAcquisition(window.location.pathname);
    saveStored(FIRST_TOUCH, firstTouch);
  }
  const properties = {};
  for (const [key, value] of Object.entries(firstTouch)) properties[`first_touch_${key}`] = value;
  for (const [key, value] of Object.entries(session.snapshot)) properties[`session_${key}`] = value;
  return { properties, sessionId: session.startedAt };
}
