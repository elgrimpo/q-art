"use client";
import { useEffect, createContext } from "react";
import { usePathname } from "next/navigation";
import { creatorEntryPage, creatorPage, creatorUseCase, trackCreatorEvent } from "../_utils/creatorAnalytics";
import { init, track, identify, setUserId, Identify } from "@amplitude/analytics-browser";
import { useStore } from "../store";
import { captureLandingVariant } from "../_utils/attribution";

const AMPLITUDE_API_KEY = process.env.NEXT_PUBLIC_AMPLITUDE_API_KEY;

const INTERNAL_EMAILS = [
  "biedermann.chris@gmail.com",
  "christopherpeterman812@gmail.com",
];

// Once a browser is known to be internal we remember it here, so we keep
// tagging it even in later anonymous/guest sessions (no re-sign-in needed).
const INTERNAL_FLAG_KEY = "qart_is_internal";

const markInternal = () => {
  const identifyEvent = new Identify();
  identifyEvent.set("is_internal", true);
  identify(identifyEvent);
};

export const AmplitudeContext = createContext({});

const AmplitudeContextProvider = ({ children }) => {
  const user = useStore((state) => state.user);
  const pathname = usePathname();

  useEffect(() => {
    init(AMPLITUDE_API_KEY, {
      defaultTracking: { pageViews: false, formInteractions: false, fileDownloads: false },
    });
    creatorEntryPage();
    captureLandingVariant();

    // Browser-level internal tagging, independent of auth. Visit any page with
    // ?internal=1 once to opt this browser in (?internal=0 to opt out); after
    // that the flag persists and re-applies on every load, guest or not.
    try {
      const params = new URLSearchParams(window.location.search);
      if (params.get("internal") === "1") {
        localStorage.setItem(INTERNAL_FLAG_KEY, "true");
      } else if (params.get("internal") === "0") {
        localStorage.removeItem(INTERNAL_FLAG_KEY);
      }
      if (localStorage.getItem(INTERNAL_FLAG_KEY) === "true") {
        markInternal();
      }
    } catch {
      // localStorage unavailable (private mode, SSR edge) — skip silently.
    }
  }, []);

  useEffect(() => {
    if (!user?.email || user?.is_guest) return;

    setUserId(user._id);

    let isInternal = user.is_admin || INTERNAL_EMAILS.includes(user.email);
    try {
      isInternal = Boolean(isInternal || localStorage.getItem(INTERNAL_FLAG_KEY) === "true");
    } catch {
      isInternal = Boolean(isInternal);
    }

    const identifyEvent = new Identify();
    identifyEvent.set("is_internal", isInternal);
    identify(identifyEvent);

    // Remember an internal sign-in so this browser stays tagged next time,
    // even if the later session is an anonymous guest one.
    if (isInternal) {
      try {
        localStorage.setItem(INTERNAL_FLAG_KEY, "true");
      } catch {
        // ignore
      }
    }
  }, [user]);

  useEffect(() => {
    if (!pathname) return;
    const page = creatorPage(pathname);
    const useCase = creatorUseCase(page);
    trackCreatorEvent("[Amplitude] Page Viewed", {
      "[Amplitude] Page Path": page,
      ...(useCase && { use_case: useCase }),
      entry_page: creatorEntryPage(),
    });
  }, [pathname]);

  const trackAmplitudeEvent = (eventName, eventProperties) => {
    track(eventName, eventProperties);
  };

  const value = { trackAmplitudeEvent };

  return (
    <AmplitudeContext.Provider value={value}>
      {children}
    </AmplitudeContext.Provider>
  );
};

export default AmplitudeContextProvider;
