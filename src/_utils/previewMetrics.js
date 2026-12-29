import { scoreBand, trackCreatorEvent } from "./creatorAnalytics";

const pendingJobs = new Map();
const pendingImages = new Map();
const MAX_AGE_MS = 15 * 60 * 1000;

export function rememberPreviewJob(jobId, { startedAt, requestId, styleId, entryPoint, entryPage }) {
  const cutoff = performance.now() - MAX_AGE_MS;
  for (const pending of [pendingJobs, pendingImages]) {
    for (const [id, entry] of pending) {
      if (entry.startedAt < cutoff) pending.delete(id);
    }
  }
  pendingJobs.set(jobId, { startedAt, requestId, styleId, entryPoint, entryPage });
}

export function forgetPreviewJob(jobId) {
  pendingJobs.delete(jobId);
}

export function noteEarlyPreview(jobId, provider, score) {
  const entry = pendingJobs.get(jobId);
  if (entry && !entry.viewed) pendingImages.set(jobId, { ...entry, jobId, provider, score });
}

export function notePreviewSaved(jobId, image, provider) {
  const entry = pendingJobs.get(jobId);
  forgetPreviewJob(jobId);
  if (entry && !entry.viewed && image?._id && image.watermarked_image_url) {
    pendingImages.set(image._id, { ...entry, jobId, provider, score: image.scannability_score });
  }
}

export function observePreviewPaint(element, imageId) {
  if (!element || !pendingImages.has(imageId)) return undefined;

  let frame;
  let stopped = false;
  let inViewport = false;
  const canMeasure = () =>
    inViewport && document.visibilityState !== "hidden" &&
    element.isConnected && element.complete && element.naturalWidth > 0;
  const measure = () => {
    if (stopped || frame !== undefined || !canMeasure()) return;
    frame = requestAnimationFrame(() => {
      frame = requestAnimationFrame(() => {
        frame = undefined;
        if (stopped || !canMeasure()) return;
        const entry = pendingImages.get(imageId);
        cleanup();
        if (!entry) return;
        const pendingJob = pendingJobs.get(entry.jobId);
        if (pendingJob) pendingJob.viewed = true;
        for (const [key, pending] of pendingImages) {
          if (pending.jobId === entry.jobId) pendingImages.delete(key);
        }
        const elapsed = performance.now() - entry.startedAt;
        if (elapsed < 0 || elapsed > MAX_AGE_MS) return;
        trackCreatorEvent("QR Preview Visible", {
          job_id: entry.jobId,
          request_id: entry.requestId,
          style_id: entry.styleId,
          entry_point: entry.entryPoint,
          provider: entry.provider,
          entry_page: entry.entryPage,
          score_band: scoreBand(entry.score),
          click_to_preview_ms: Math.round(elapsed),
        }, { insert_id: "qr-preview-" + entry.jobId });
      });
    });
  };

  if (typeof IntersectionObserver === "undefined") return undefined;
  const observer = new IntersectionObserver(([entry]) => {
    inViewport = entry.isIntersecting;
    measure();
  });
  function cleanup() {
    stopped = true;
    if (frame !== undefined) cancelAnimationFrame(frame);
    observer.disconnect();
    element.removeEventListener("load", measure);
    document.removeEventListener("visibilitychange", measure);
  }

  element.addEventListener("load", measure);
  document.addEventListener("visibilitychange", measure);
  observer.observe(element);
  return cleanup;
}
