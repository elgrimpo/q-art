/** @jest-environment node */
import { getBackendToken } from "../_utils/backendAuth";
import { getImageById, getImages, setImageSharing } from "../_utils/ImagesUtils";
import { GET as download } from "../app/api/images/download/[imageId]/route";
import { GET as preview } from "../app/api/images/preview/[imageId]/route";
import { GET as original } from "../app/api/admin/original/[imageId]/route";
import { GET as watermark } from "../app/api/admin/watermarked/[imageId]/route";
import { generateMetadata } from "../app/images/[imageId]/page";

jest.mock("server-only", () => ({}));
jest.mock("../_utils/backendAuth", () => ({ getBackendToken: jest.fn() }));
jest.mock("../_utils/userUtils", () => ({}));
jest.mock("../app/images/[imageId]/ImageDetailContent", () => () => null);
jest.mock("next/cache", () => ({ revalidateTag: jest.fn() }));

const imageId = "507f1f77bcf86cd799439011";
const context = { params: { imageId } };
const request = new Request("http://localhost/");
const base = "http://backend";
const image = { _id: imageId, is_shared: true, watermarked_image_url: "/api/images/preview/" + imageId };

beforeEach(() => {
  process.env.NEXT_PUBLIC_BACKEND_URL = base;
  jest.spyOn(global, "fetch");
  getBackendToken.mockResolvedValue("owner");
});
afterEach(() => jest.restoreAllMocks());

test("gallery and metadata recheck identity and publication after withdrawal", async () => {
  fetch.mockResolvedValueOnce(Response.json([image]))
    .mockResolvedValueOnce(Response.json({ ...image, is_shared: true, unlocked: true }))
    .mockResolvedValueOnce(Response.json({ is_shared: false }))
    .mockResolvedValueOnce(Response.json({ ...image, is_shared: false }));
  await getImages({ scope: "mine" });
  const meta = await generateMetadata(context);
  expect(meta.openGraph.images).toEqual([image.watermarked_image_url]);
  expect(meta.twitter.images).toEqual(meta.openGraph.images);
  await setImageSharing(imageId, false);
  expect(fetch.mock.calls[2][1]).toMatchObject({ method: "PUT", body: '{"is_shared":false}' });
  const withdrawn = await generateMetadata(context);
  expect(withdrawn.openGraph).toBeUndefined();
  expect(withdrawn.twitter).toBeUndefined();
  for (const [, options] of fetch.mock.calls) {
    expect(options).toMatchObject({ cache: "no-store", headers: { Authorization: "Bearer owner" } });
  }
});

test("anonymous detail and preview fetch without credentials, HD requires a session", async () => {
  getBackendToken.mockResolvedValue(null);
  fetch.mockResolvedValueOnce(Response.json(image))
    .mockResolvedValueOnce(new Response(null, { status: 404 }));
  await getImageById(imageId);
  expect((await preview(request, context)).status).toBe(404);
  expect((await download(request, context)).status).toBe(401);
  expect(fetch).toHaveBeenCalledTimes(2);
  for (const [, options] of fetch.mock.calls) expect(options.headers).toEqual({});
});

test.each([
  [preview, "images/preview"], [download, "images/download"],
  [original, "admin/download"], [watermark, "admin/watermarked"],
])("media proxy checks authorization and content type for %s at %s", async (route, path) => {
  fetch.mockResolvedValueOnce(new Response("image", { headers: { "Content-Type": "image/png" } }))
    .mockResolvedValueOnce(new Response("unexpected"));
  const result = await route(request, context);
  expect(await result.text()).toBe("image");
  expect(result.headers.get("cache-control")).toBe("private, no-store");
  expect(fetch).toHaveBeenCalledWith(base + "/api/" + path + "/" + imageId, expect.objectContaining({
    headers: { Authorization: "Bearer owner" }, cache: "no-store", redirect: "error",
  }));
  expect((await route(request, context)).status).toBe(502);
});

test.each([
  { is_shared: undefined },
  { is_shared: false },
  { image_url: "https://example.test/original.png" },
  { watermarked_image_url: "https://example.test/preview.png" },
  { prompt: "private" },
])("old or private records cannot reach public pages (%j)", async fields => {
  getBackendToken.mockResolvedValue(null);
  const row = { ...image, ...fields };
  fetch.mockResolvedValueOnce(Response.json([row])).mockResolvedValueOnce(Response.json(row));
  await expect(getImages({ scope: "public" })).rejects.toThrow("Incompatible gallery");
  await expect(getImageById(imageId)).rejects.toThrow("Incompatible gallery");
});
