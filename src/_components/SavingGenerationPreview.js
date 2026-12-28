"use client";

import { useEffect, useRef, useState } from "react";
import { Box, Button, Typography } from "@mui/material";
import { observePreviewPaint } from "@/_utils/previewMetrics";

export default function SavingGenerationPreview({ jobId, score, retrySave }) {
  const [source, setSource] = useState(null);
  const media = useRef(null);

  useEffect(() => {
    const controller = new AbortController();
    let localUrl;
    async function loadPreview() {
      try {
        const response = await fetch("/api/generate/preview/" + encodeURIComponent(jobId), {
          cache: "no-store",
          signal: controller.signal,
        });
        if (!response.ok || response.headers.get("content-type") !== "image/png") return;
        const png = await response.blob();
        if (!controller.signal.aborted) {
          localUrl = URL.createObjectURL(png);
          setSource(localUrl);
        }
      } catch {
        // Final publication remains the fallback if the staged image expires.
      }
    }
    loadPreview();
    return () => {
      controller.abort();
      if (localUrl) URL.revokeObjectURL(localUrl);
    };
  }, [jobId]);

  useEffect(() => {
    if (!source) return undefined;
    return observePreviewPaint(media.current, jobId);
  }, [jobId, source]);

  return (
    <Box sx={{ p: { xs: 2, sm: 3 } }}>
      <Typography variant="body2" role="status">
        {retrySave ? "Your image couldn’t be saved." : "Saving your image…"}
      </Typography>
      {retrySave && <Button onClick={retrySave}>Retry Save</Button>}
      {source && (
        <>
          <Box
            component="img"
            ref={media}
            src={source}
            alt="Watermarked QR preview"
            sx={{ display: "block", width: "100%", aspectRatio: "1 / 1", objectFit: "contain", mt: 1 }}
          />
          <Typography variant="body2" sx={{ mt: 1 }}>
            {Number.isFinite(score) ? `Scannability ${score}/100` : "Scannability unavailable"}
          </Typography>
        </>
      )}
    </Box>
  );
}
