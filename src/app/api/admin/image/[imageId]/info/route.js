import { getBackendToken } from "@/_utils/backendAuth";

export const dynamic = "force-dynamic";

export async function GET(request, { params }) {
  const headers = { "Cache-Control": "private, no-store" };
  const { imageId } = params;
  if (!/^[0-9a-f]{24}$/i.test(imageId)) return new Response(null, { status: 404, headers });
  const token = await getBackendToken();
  if (!token) return new Response(null, { status: 401, headers });

  const res = await fetch(
    `${process.env.NEXT_PUBLIC_BACKEND_URL}/api/admin/image/${imageId}/info`,
    { headers: { Authorization: `Bearer ${token}` }, cache: "no-store", redirect: "error" }
  );
  if (!res.ok) return new Response(null, { status: res.status, headers });
  return Response.json(await res.json(), { headers });
}
