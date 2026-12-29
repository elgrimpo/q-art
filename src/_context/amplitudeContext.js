"use client";
import { useEffect, useRef, useState, createContext } from "react";
import { usePathname } from "next/navigation";
import { Box, Button, Stack, Typography } from "@mui/material";
import { init, identify, setUserId, setOptOut, Identify } from "@amplitude/analytics-browser";
import { useStore } from "../store";
import { captureLandingVariant } from "../_utils/attribution";
import {
  INTERNAL_FLAG_KEY, creatorEntryPage, creatorPage, isInternalCreator, trackCreatorEvent,
} from "../_utils/creatorAnalytics";
import { acquisitionContext, getConsent, setConsent } from "../_utils/acquisition";

const AMPLITUDE_API_KEY = process.env.NEXT_PUBLIC_AMPLITUDE_API_KEY;

export const AmplitudeContext = createContext({});

export default function AmplitudeContextProvider({ children }) {
  const user = useStore((state) => state.user);
  const pathname = usePathname();
  const [consent, setConsentState] = useState(undefined);
  const [showPreferences, setShowPreferences] = useState(false);
  const initialized = useRef(false);
  const identifiedUser = useRef(null);
  const signedIn = Boolean(user?.email && !user.is_guest);
  const userId = signedIn ? user._id : undefined;
  const staff = isInternalCreator(user);

  useEffect(() => {
    const refresh = () => setConsentState(getConsent() ?? null);
    refresh();
    window.addEventListener("focus", refresh);
    return () => window.removeEventListener("focus", refresh);
  }, []);

  useEffect(() => {
    // The guest sign-in document is an intermediate redirect, not a landing.
    if (!pathname || pathname.startsWith("/api/auth/")) return;
    if (consent !== "granted") {
      if (initialized.current) setOptOut(true);
      return;
    }
    if (!initialized.current) {
      const acquisition = acquisitionContext();
      init(AMPLITUDE_API_KEY, {
        defaultTracking: false,
        optOut: false,
        sessionId: acquisition?.sessionId,
      });
      initialized.current = true;
      captureLandingVariant();
    } else {
      setOptOut(false);
    }

    const internalTag = new URLSearchParams(window.location.search).get("internal");
    let browserInternal = internalTag === "1";
    try {
      if (internalTag === "0") localStorage.removeItem(INTERNAL_FLAG_KEY);
      if (staff || browserInternal) localStorage.setItem(INTERNAL_FLAG_KEY, "true");
      browserInternal = localStorage.getItem(INTERNAL_FLAG_KEY) === "true";
    } catch {
      // Still identify known staff if the browser blocks storage.
    }
    if (identifiedUser.current !== userId) setUserId(userId);
    identifiedUser.current = userId;
    if (userId || staff || browserInternal || internalTag === "0") {
      const event = new Identify();
      event.set("is_internal", Boolean(staff || browserInternal));
      identify(event);
    }
  }, [consent, pathname, staff, userId]);

  useEffect(() => {
    if (consent !== "granted" || !pathname || pathname.startsWith("/api/auth/")) return;
    trackCreatorEvent("[Amplitude] Page Viewed", {
      "[Amplitude] Page Path": creatorPage(pathname),
      entry_page: creatorEntryPage(),
    });
  }, [consent, pathname]);

  const choose = (granted) => {
    setConsent(granted);
    setConsentState(getConsent() ?? null);
    setShowPreferences(false);
  };
  const showBanner = pathname && !pathname.startsWith("/api/auth/") &&
    (showPreferences || (consent === null && Boolean(AMPLITUDE_API_KEY)));

  return (
    <AmplitudeContext.Provider value={{
      trackAmplitudeEvent: trackCreatorEvent,
      openAnalyticsPreferences: () => setShowPreferences(true),
    }}>
      {children}
      {showBanner && (
        <Box component="section" aria-label="Analytics preferences" sx={{
          position: "fixed", bottom: 16, left: 16, right: 16, maxWidth: 480, zIndex: 1200,
          mx: "auto", p: 2, border: 1, borderColor: "divider", borderRadius: 2,
          bgcolor: "background.paper", boxShadow: 4,
        }}>
          <Typography variant="body2" sx={{ mb: 1 }}>
            Allow optional analytics to help us understand how people find and use QR AI?
          </Typography>
          <Stack direction="row" spacing={1} justifyContent="flex-end">
            <Button onClick={() => choose(false)}>Decline</Button>
            <Button variant="contained" onClick={() => choose(true)}>Allow analytics</Button>
          </Stack>
        </Box>
      )}
    </AmplitudeContext.Provider>
  );
}
