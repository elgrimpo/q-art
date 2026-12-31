"use server";
//Libraries imports

import axios from "axios";
import { notFound } from "next/navigation";
import { revalidateTag } from 'next/cache'
import { getBackendToken } from "./backendAuth";


// App imports

/* -------------------------------------------------------------------------- */
/*                               GET IMAGE BY ID                              */
/* -------------------------------------------------------------------------- */

async function imageReadOptions() {
  const token = await getBackendToken();
  return {
    cache: "no-store",
    redirect: "error",
    headers: token ? { Authorization: "Bearer " + token } : {},
  };
}

// During a rolling release, an older API may still send original object
// URLs and full records. Reject the entire response before rendering it.
function checkedImage(image, publicOnly) {
  const preview = image?.watermarked_image_url;
  if (
    typeof image?.is_shared !== "boolean" ||
    "image_url" in image ||
    (preview !== undefined && preview !== "/api/images/preview/" + image._id) ||
    (publicOnly && (!image.is_shared || !preview || "user_id" in image || "prompt" in image))
  ) {
    throw new Error("Incompatible gallery response");
  }
  return image;
}

export const getImageById = async (imageId) => {
  if (!/^[0-9a-f]{24}$/i.test(imageId)) return notFound();
  const options = await imageReadOptions();
  const response = await fetch(
    `${process.env.NEXT_PUBLIC_BACKEND_URL}/api/images/get/${imageId}`,
    options
  );
  if (response.status === 404) return notFound();
  if (!response.ok) throw new Error("Failed to fetch image");
  return checkedImage(await response.json(), !options.headers.Authorization);
};

export const setImageSharing = async (imageId, isShared) => {
  if (!/^[0-9a-f]{24}$/i.test(imageId) || typeof isShared !== "boolean") {
    throw new Error("Invalid sharing request");
  }
  const token = await getBackendToken();
  if (!token) throw new Error("Sign in to manage sharing");
  const response = await fetch(
    `${process.env.NEXT_PUBLIC_BACKEND_URL}/api/images/sharing/${imageId}`,
    {
      cache: "no-store",
      redirect: "error",
      method: "PUT",
      headers: { Authorization: `Bearer ${token}`, "Content-Type": "application/json" },
      body: JSON.stringify({ is_shared: isShared }),
    }
  );
  if (!response.ok) throw new Error("Could not change sharing");
  revalidateTag("images");
  return response.json();
};

export const getImages = async (params) => {
  "use server";
  const cleaned = Object.fromEntries(
    Object.entries(params).filter(([, v]) => v !== undefined && v !== null)
  );
  const queryParams = new URLSearchParams(cleaned).toString();

  const response = await fetch(
    `${process.env.NEXT_PUBLIC_BACKEND_URL}/api/images/get?${queryParams}`,
    await imageReadOptions()
  );
  if (!response.ok) throw new Error("Failed to fetch images");
  const publicOnly = !["mine", "admin"].includes(cleaned.scope);
  return (await response.json()).map(image => checkedImage(image, publicOnly));
};

/* -------------------------------------------------------------------------- */
/*                              START GENERATION                              */
/* -------------------------------------------------------------------------- */

export const startGeneration = async (generateFormValues, user, key = crypto.randomUUID(), analytics) => {
  const token = await getBackendToken();
  // style_title is kept client-side for display/local logic (e.g. seed-reset
  // comparisons) but the backend resolves the canonical title from the DB —
  // drop it before sending.
  const { style_title, ...rest } = generateFormValues;
  const payload = {
    ...rest,
    ...(analytics && { analytics }),
    qr_weight: Math.round(Number(generateFormValues.qr_weight) || 0),
  };
  const url = process.env.NEXT_PUBLIC_BACKEND_URL + "/api/generate/start";

  const submit = () => fetch(url, {
    method: "POST",
    credentials: "include",
    headers: {
      Authorization: "Bearer " + token,
      "Content-Type": "application/json",
      "Idempotency-Key": key,
    },
    body: JSON.stringify(payload),
    signal: AbortSignal.timeout(15000),
  });
  // A lost acknowledgement can still mean the API accepted this click.
  const response = await submit().catch(() => submit());
  if (!response.ok) {
    const data = await response.json().catch(() => ({}));
    const detail = data?.detail || "GenerationFailed";
    throw new Error(
      detail === "Insufficient credits" ? "InsufficientCredits" : "GenerationFailed"
    );
  }
  return response.json(); // { job_id }
};

/* -------------------------------------------------------------------------- */
/*                            GET GENERATION PROGRESS                         */
/* -------------------------------------------------------------------------- */

export const retryGenerationSave = async (jobId) => {
  const token = await getBackendToken();
  const response = await fetch(
    process.env.NEXT_PUBLIC_BACKEND_URL + "/api/generate/retry-save/" + encodeURIComponent(jobId),
    { method: "POST", headers: { Authorization: "Bearer " + token }, cache: "no-store" },
  );
  if (!response.ok) {
    throw new Error(response.status === 410 ? "SaveExpired" : "SaveRetryFailed");
  }
  return response.json();
};

export const getGenerationProgress = async (jobId) => {
  const token = await getBackendToken();
  const response = await fetch(
    `${process.env.NEXT_PUBLIC_BACKEND_URL}/api/generate/progress/${jobId}`,
    {
      method: "GET",
      credentials: "include",
      headers: { Authorization: `Bearer ${token}` },
      cache: "no-store",
    }
  );
  if (!response.ok) {
    const err = new Error("Failed to fetch generation progress");
    err.status = response.status;
    throw err;
  }
  const progress = await response.json(); // { status, percent, stage, eta, result?, error? }
  // GenerateForm.js and IteratePanel.js poll this directly (via
  // useGenerationPolling) instead of going through generateImage() below —
  // this is the only place in that flow that runs server-side, so it's
  // where the 'images'/'user' cache tags must be revalidated on success.
  if (progress.status === "succeeded") {
    revalidateTag('images');
    revalidateTag('user');
  }
  return progress;
};

/* -------------------------------------------------------------------------- */
/*                       GENERATE IMAGE (poll to completion)                  */
/* -------------------------------------------------------------------------- */

// Convenience wrapper for callers that just want the finished image and don't
// need incremental progress (IteratePanel's New Variation / Retry).
// GenerateForm.js polls startGeneration/getGenerationProgress directly instead,
// so it can show live percent while waiting.
export const generateImage = async (generateFormValues, user) => {
  const { job_id } = await startGeneration(generateFormValues, user);
  for (;;) {
    const progress = await getGenerationProgress(job_id);
    if (progress.status === "succeeded") {
      revalidateTag('images');
      revalidateTag('user');
      return progress.result;
    }
    if (progress.status === "failed") {
      throw new Error(progress.error || "GenerationFailed");
    }
    await new Promise((resolve) => setTimeout(resolve, 1200));
  }
};

/* -------------------------------------------------------------------------- */
/*                                DELETE IMAGE                                */
/* -------------------------------------------------------------------------- */

export const deleteImage = async (id) => {
  const token = await getBackendToken();
  try {
    await axios.delete(`${process.env.NEXT_PUBLIC_BACKEND_URL}/api/images/delete/${id}`, {
      headers: { Authorization: `Bearer ${token}` },
    });
  } catch (error) {
    if (error.response?.status === 409) {
      return { blocked: "Deletion is on hold until checkout expires or HD preparation finishes." };
    }
    throw error;
  }
  revalidateTag("images");
  return true;
};

/* -------------------------------------------------------------------------- */
/*                                 LIKE IMAGE                                 */
/* -------------------------------------------------------------------------- */

export const likeImage = async (imageId, userId) => {
  const token = await getBackendToken();
  return new Promise((resolve, reject) => {
    axios
      .put(
        `${process.env.NEXT_PUBLIC_BACKEND_URL}/api/images/like/${imageId}`,
        null,
        {
          headers: { Authorization: `Bearer ${token}` },
        }
      )
      .then(() => {
        revalidateTag('images')
        resolve(true);
      })
      .catch((err) => {
        reject(err);
      });
  });
};

/* -------------------------------------------------------------------------- */
/*                              BOOKMARK IMAGE (admin)                        */
/* -------------------------------------------------------------------------- */

export const bookmarkImage = async (id) => {
  const token = await getBackendToken();
  const res = await fetch(
    `${process.env.NEXT_PUBLIC_BACKEND_URL}/api/images/bookmark/${id}`,
    {
      method: "PUT",
      headers: { Authorization: `Bearer ${token}` },
    }
  );
  if (!res.ok) throw new Error("Failed to toggle bookmark");
  return res.json();
};

/* -------------------------------------------------------------------------- */
/*                             BOOKMARK HERO (admin)                          */
/* -------------------------------------------------------------------------- */

export const bookmarkHero = async (id) => {
  const token = await getBackendToken();
  const res = await fetch(
    `${process.env.NEXT_PUBLIC_BACKEND_URL}/api/images/hero/${id}`,
    {
      method: "PUT",
      headers: { Authorization: `Bearer ${token}` },
    }
  );
  if (!res.ok) throw new Error("Failed to toggle hero");
  return res.json();
};

/* -------------------------------------------------------------------------- */
/*                           ADMIN DOWNLOAD IMAGE                             */
/* -------------------------------------------------------------------------- */

export const adminDownloadImage = async (id) => {
  const token = await getBackendToken();
  const res = await fetch(
    `${process.env.NEXT_PUBLIC_BACKEND_URL}/api/admin/download/${id}`,
    {
      headers: { Authorization: `Bearer ${token}` },
      cache: "no-store",
      redirect: "error",
    }
  );
  if (!res.ok) throw new Error("Failed to download image");
  return res.blob();
};

/* -------------------------------------------------------------------------- */
/*                               UNLOCK IMAGE                                 */
/* -------------------------------------------------------------------------- */

export const unlockImage = async (imageId, stripeSessionId) => {
  const token = await getBackendToken();
  const params = stripeSessionId ? { stripe_session_id: stripeSessionId } : {};
  try {
    const response = await axios.post(
      `${process.env.NEXT_PUBLIC_BACKEND_URL}/api/unlock/${imageId}`,
      null,
      { params, headers: { Authorization: `Bearer ${token}` } }
    );
    revalidateTag("images");
    return response.data;
  } catch (error) {
    const state = error.response?.data?.detail;
    if (error.response?.status === 409 && ["PaymentProcessing", "PaymentReview"].includes(state)) {
      return { state };
    }
    throw new Error("HD preparation unavailable");
  }
};
