import { useEffect, useRef, useState } from "react";
import { getGenerationProgress } from "./ImagesUtils";
import { forgetPreviewJob, noteEarlyPreview, notePreviewSaved } from "./previewMetrics";

const POLL_INTERVAL_MS = 1200;
const MAX_FAILED_ATTEMPTS = 3;
// Matches the backend's FAL_GENERATE_TIMEOUT_SECONDS (300s). A fal cold start
// (first use of a checkpoint/LoRA on a fresh worker) measured ~160s; warm
// generations finish in ~10s.
const MAX_TOTAL_MS = 300000;

// Shared by GenerateForm.js and IteratePanel.js: polls getGenerationProgress
// until the job succeeds or fails, retrying transient poll-request failures
// and giving up after ~5 minutes. `initialPercent` lets a caller seed the
// bar from a previously-known value (e.g. IteratePanel resuming a session
// that survived the image-detail modal being closed and reopened) instead
// of flashing back to 0% while the first poll is still in flight.
export function useGenerationPolling(jobId, { onSucceeded, onFailed, onProgress, onPreview, initialPercent = 0, pollRevision = 0 } = {}) {
  const [percent, setPercent] = useState(initialPercent);
  const timerRef = useRef(null);
  const callbacksRef = useRef({ onSucceeded, onFailed, onProgress, onPreview });
  callbacksRef.current = { onSucceeded, onFailed, onProgress, onPreview };

  useEffect(() => {
    if (!jobId) return undefined;

    setPercent(initialPercent);
    let cancelled = false;
    const startedAt = Date.now();
    let failedAttempts = 0;
    let previewReported = false;

    const tick = () => {
      getGenerationProgress(jobId)
        .then((progress) => {
          if (cancelled) return;
          failedAttempts = 0;
          const nextPercent = progress.percent ?? 0;
          setPercent(nextPercent);
          callbacksRef.current.onProgress?.(nextPercent);

          if (progress.status === "succeeded") {
            notePreviewSaved(jobId, progress.result, progress.provider);
            callbacksRef.current.onSucceeded(progress.result);
            return;
          }
          if (progress.preview_available && !previewReported) {
            previewReported = true;
            noteEarlyPreview(jobId, progress.provider, progress.preview_score);
            callbacksRef.current.onPreview?.({ jobId, score: progress.preview_score });
          }
          if (progress.status === "failed") {
            if (progress.recovery_action !== "retry_save") forgetPreviewJob(jobId);
            const error = new Error(progress.error || "GenerationFailed");
            error.recoveryAction = progress.recovery_action;
            callbacksRef.current.onFailed(error);
            return;
          }
          if (Date.now() - startedAt > MAX_TOTAL_MS) {
            callbacksRef.current.onFailed(new Error("GenerationFailed"));
            return;
          }
          timerRef.current = setTimeout(tick, POLL_INTERVAL_MS);
        })
        .catch((error) => {
          if (cancelled) return;
          failedAttempts += 1;
          if (failedAttempts > MAX_FAILED_ATTEMPTS) {
            callbacksRef.current.onFailed(error);
            return;
          }
          timerRef.current = setTimeout(tick, POLL_INTERVAL_MS);
        });
    };
    tick();

    return () => {
      cancelled = true;
      if (timerRef.current) clearTimeout(timerRef.current);
    };
  }, [jobId, pollRevision]);

  return percent;
}
