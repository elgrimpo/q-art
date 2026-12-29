import useCases from "./use-cases.json";
import { stylesWithLandingPage } from "./ImageStyles";

export { useCases };

export const pathForUseCase = (slug) => `/use-cases/${slug}`;
export const canonicalUseCaseUrl = (slug) => `https://www.qr-ai.co${pathForUseCase(slug)}`;
export const findUseCase = (slug) => useCases.find((page) => page.slug === slug);

export function generateHrefForUseCase(slug, { style, text }) {
  const params = new URLSearchParams({ style, use_case: slug });
  if (text) params.set("prompt", text);
  return `/generate?${params}`;
}

export const styleStockAssets = stylesWithLandingPage().flatMap((style) =>
  (style.landingPage.perfectFor || []).map((card) => ({
    ...card,
    assetId: card.imageUrl.split("/").at(-1).replace(/\.webp$/, ""),
  })),
);

const stockById = new Map(styleStockAssets.map((asset) => [asset.assetId, asset]));

export function stockAsset(assetId) {
  const asset = stockById.get(assetId);
  if (!asset) throw new Error(`Unknown Styles stock asset: ${assetId}`);
  return asset;
}

export function styleGalleryImage(assetId) {
  return `https://qrartimageswatermarked.s3.us-west-1.amazonaws.com/${assetId}.png`;
}

export function generateCarouselCards() {
  const mapped = new Map();
  for (const page of useCases) {
    for (const card of page.carousel) {
      if (mapped.has(card.assetId)) {
        throw new Error(`Duplicate Generate carousel mapping: ${card.assetId}`);
      }
      stockAsset(card.assetId);
      const photo = stockAsset(card.photoId ?? card.assetId);
      mapped.set(card.assetId, {
        ...card,
        image: photo.imageUrl,
        icon: photo.icon,
        href: pathForUseCase(page.slug),
        slug: page.slug,
      });
    }
  }
  const ordered = styleStockAssets.map(({ assetId }) => {
    if (!mapped.has(assetId)) throw new Error(`Missing Generate carousel mapping: ${assetId}`);
    return mapped.get(assetId);
  });
  return [...ordered.filter((card) => card.lead), ...ordered.filter((card) => !card.lead)];
}
