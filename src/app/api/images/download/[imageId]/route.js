import { getBackendToken } from "@/_utils/backendAuth";

export const dynamic = "force-dynamic";

const headers = {
  "Cache-Control": "private, no-store",
  "X-Content-Type-Options": "nosniff",
};

export async function GET(request, { params }) {
  const token = await getBackendToken();
  if (!token) return new Response(null, { status: 401, headers });
  const imageId = params.imageId;
  if (!/^[0-9a-f]{24}$/i.test(imageId)) {
    return new Response(null, { status: 404, headers });
  }

  try {
    const url = process.env.NEXT_PUBLIC_BACKEND_URL + "/api/images/download/" + encodeURIComponent(imageId);
    const backend = await fetch(url, {
      headers: { Authorization: "Bearer " + token },
      cache: "no-store",
      redirect: "error",
      signal: request.signal,
    });
    if (!backend.ok) return new Response(null, { status: backend.status, headers });
    if (backend.headers.get("content-type") !== "image/png" || !backend.body) {
      return new Response(null, { status: 502, headers });
    }
    return new Response(backend.body, { headers: { ...headers, "Content-Type": "image/png" } });
  } catch {
    return new Response(null, { status: 502, headers });
  }
}
