import { imageResponse } from "@/_utils/imageResponse";

export const dynamic = "force-dynamic";

export function GET(request, { params }) {
  return imageResponse(request, params.imageId, "admin/watermarked", true);
}
