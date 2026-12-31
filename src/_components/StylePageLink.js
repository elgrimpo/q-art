"use client";

import Link from "next/link";
import { trackCreatorEvent } from "@/_utils/creatorAnalytics";

export default function StylePageLink({ slug, placement, ...props }) {
  function trackClick() {
    trackCreatorEvent("QR Style Link Clicked", {
      style_slug: slug,
      placement,
    });
  }

  return (
    <Link {...props} href={`/styles/${slug}`} onClick={trackClick}
      onAuxClick={(event) => {
        if (event.button === 1) trackClick();
      }}
    />
  );
}
