import { getImages } from "@/_utils/ImagesUtils";

export const IMAGES_PER_PAGE = 12;

export function getFeaturedImages(page) {
  return getImages({ scope: "public", page, images_per_page: IMAGES_PER_PAGE });
}
