import "server-only";
import { getBackendToken } from "@/_utils/backendAuth";

const headers = {
  "Cache-Control": "private, no-store",
  "X-Content-Type-Options": "nosniff",
};

export async function imageResponse(request, imageId, endpoint, attachment = false) {
  const token = await getBackendToken();
  if (!token && endpoint !== "images/preview") return new Response(null, { status: 401, headers });
  if (!/^[0-9a-f]{24}$/i.test(imageId)) {
    return new Response(null, { status: 404, headers });
  }

  try {
    const url = process.env.NEXT_PUBLIC_BACKEND_URL + "/api/" + endpoint + "/" + encodeURIComponent(imageId);
    const backend = await fetch(url, {
      headers: token ? { Authorization: "Bearer " + token } : {},
      cache: "no-store",
      redirect: "error",
      signal: request.signal,
    });
    if (!backend.ok) return new Response(null, { status: backend.status, headers });
    if (backend.headers.get("content-type") !== "image/png" || !backend.body) {
      return new Response(null, { status: 502, headers });
    }
    const responseHeaders = { ...headers, "Content-Type": "image/png" };
    if (attachment) {
      const suffix = endpoint === "admin/watermarked" ? "-watermarked" : "";
      responseHeaders["Content-Disposition"] = `attachment; filename="QR-art-${imageId}${suffix}.png"`;
    }
    return new Response(backend.body, { headers: responseHeaders });
  } catch {
    return new Response(null, { status: 502, headers });
  }
}
