"use client";

import React, { useState } from "react";
import { Button, CircularProgress } from "@mui/material";
import LockOpenIcon from "@mui/icons-material/LockOpen";
import DownloadIcon from "@mui/icons-material/Download";
import { flush } from "@amplitude/analytics-browser";
import { creatorImageProperties, trackCreatorEvent } from "@/_utils/creatorAnalytics";
import { useStore } from "@/store";
import { createUnlockCheckout } from "@/_utils/paymentUtils";
import { adminDownloadImage } from "@/_utils/ImagesUtils";
import { EVENTS, UNLOCK_PRICE, CURRENCY } from "@/_utils/analytics";

function saveDownload(blob) {
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = "QR-art.png";
  document.body.appendChild(link);
  link.click();
  link.remove();
  // Give browsers time to consume the object URL after the click.
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

export default function UnlockButton({ image, isAdmin = false }) {
  const { openAlert } = useStore();
  const [loading, setLoading] = useState(false);

  // Admin bypass: download without unlocking
  if (isAdmin && !image?.unlocked) {
    const handleAdminDownload = async () => {
      setLoading(true);
      try {
        const blob = await adminDownloadImage(image._id);
        saveDownload(blob);
      } catch {
        openAlert("error", "Could not download image.");
      } finally {
        setLoading(false);
      }
    };

    return (
      <Button
        variant="contained"
        color="secondary"
        startIcon={loading ? <CircularProgress size={16} color="inherit" /> : <DownloadIcon />}
        onClick={handleAdminDownload}
        disabled={loading}
      >
        {loading ? "Downloading…" : "Download HD (admin)"}
      </Button>
    );
  }

  if (image?.unlocked) {
    const handleDownload = async () => {
      setLoading(true);
      const properties = creatorImageProperties(image);
      try {
        const response = await fetch("/api/images/download/" + encodeURIComponent(image._id), {
          cache: "no-store",
        });
        if (!response.ok || response.headers.get("content-type") !== "image/png") {
          throw new Error("Download unavailable");
        }
        saveDownload(await response.blob());
        trackCreatorEvent("Download Image", { ...properties, download_kind: "hd" });
      } catch {
        trackCreatorEvent("Download Image Failed", { ...properties, download_kind: "hd" });
        openAlert("error", "Could not download image.");
      } finally {
        setLoading(false);
      }
    };
    return (
      <Button
        variant="contained"
        color="secondary"
        startIcon={loading ? <CircularProgress size={16} color="inherit" /> : <DownloadIcon />}
        onClick={handleDownload}
        disabled={loading}
      >
        Download HD
      </Button>
    );
  }

  const handleUnlock = async () => {
    const properties = creatorImageProperties(image);
    setLoading(true);
    try {
      trackCreatorEvent("Unlock Image Clicked", properties);
      const checkout = await createUnlockCheckout(image._id);
      if (checkout?.state === "PaymentRecorded") {
        // Reload the authoritative owner view, even from a stale modal.
        window.location.href = "/images/" + encodeURIComponent(image._id);
        return;
      }
      if (checkout?.state === "PaymentReview") {
        openAlert("info", "Your payment needs review. Please contact support before trying again.");
        return;
      }
      if (checkout?.state === "PaymentProcessing") {
        openAlert("info", "Your payment is processing. Check My Codes later for your HD image.");
        return;
      }
      if (checkout?.state === "CheckoutInProgress") {
        openAlert("info", "Checkout is starting. Check your other tab or try again in a moment.");
        return;
      }
      if (typeof checkout === "string" && checkout) {
        trackCreatorEvent(EVENTS.CHECKOUT_STARTED, {
          ...properties,
          price: UNLOCK_PRICE,
          currency: CURRENCY,
        });
        flush?.();
        window.location.href = checkout;
      } else {
        trackCreatorEvent(EVENTS.PURCHASE_FAILED, {
          ...properties,
          stage: "checkout_creation",
        });
        openAlert("error", "Could not start checkout. Please try again.");
      }
    } catch {
      trackCreatorEvent(EVENTS.PURCHASE_FAILED, {
        ...properties,
        stage: "checkout_creation",
      });
      openAlert("error", "Could not start checkout. Please try again.");
    } finally {
      setLoading(false);
    }
  };

  return (
    <Button
      variant="contained"
      color="secondary"
      startIcon={loading ? <CircularProgress size={16} color="inherit" /> : <LockOpenIcon />}
      onClick={handleUnlock}
      disabled={loading}
    >
      {loading ? "Loading…" : "Unlock HD — $3.99"}
    </Button>
  );
}
