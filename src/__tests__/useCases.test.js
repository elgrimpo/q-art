import { generateMetadata, generateStaticParams } from "../app/(marketing)/use-cases/[slug]/page";
import sitemap from "../app/sitemap";
import { findStyleByLandingSlug } from "../_utils/ImageStyles";
import { STYLE_ICONS } from "../_utils/styleIcons";
import { canonicalUseCaseUrl, generateHrefForUseCase, stockAsset, useCases } from "../_utils/useCases";

test("use-case content drives routes, unique metadata, canonical sitemap entries and valid assets", () => {
  const fields = ["slug", "title", "description", "heading", "intro"];
  for (const key of fields) {
    const values = useCases.map((page) => String(page[key]));
    expect(values.every((value) => value.trim() && value !== "undefined")).toBe(true);
    expect(new Set(values).size).toBe(useCases.length);
  }
  expect(generateStaticParams()).toEqual(useCases.map(({ slug }) => ({ slug })));
  const sitemapUrls = sitemap().map(({ url }) => url);
  expect(sitemapUrls.filter((url) => url.includes("/use-cases/"))).toEqual(
    useCases.map(({ slug }) => canonicalUseCaseUrl(slug)),
  );

  for (const page of useCases) {
    const metadata = generateMetadata({ params: { slug: page.slug } });
    expect(metadata).toMatchObject({
      title: page.title,
      description: page.description,
      alternates: { canonical: canonicalUseCaseUrl(page.slug) },
    });
    expect(page.heading).toHaveLength(2);
    expect(page.highlights).toHaveLength(3);
    expect(page.perfectFor).toHaveLength(3);
    expect(page.examples.length).toBeGreaterThan(1);
    expect(page.examples.map(({ assetId }) => assetId)).toContain(page.hero);
    expect(page.guidance.heading).toBeTruthy();
    expect(page.guidance.steps.length).toBeGreaterThan(1);
    expect(page.galleryTitle).toBeTruthy();
    expect(page.actions.generate.label).toBeTruthy();
    expect(page.actions.explore).toEqual({ href: "/explore", label: expect.any(String) });
    expect(page.actions.heading).toBeTruthy();
    expect(page.actions.description).toBeTruthy();
    expect(page.carousel.length).toBeGreaterThan(0);
    expect(page.related.length).toBeGreaterThan(0);
    expect(page.prompts.length).toBeGreaterThan(1);
    for (const { icon, label } of page.highlights) {
      expect(STYLE_ICONS[icon]).toBeDefined();
      expect(label).toBeTruthy();
    }
    for (const { assetId, alt, title, description } of page.perfectFor) {
      expect(stockAsset(assetId).imageUrl).toContain(assetId);
      expect([alt, title, description].every(Boolean)).toBe(true);
    }
    for (const { assetId, alt, caption, destination } of page.examples) {
      expect(assetId).toMatch(/^[0-9a-f]{24}$/);
      expect([alt, caption, destination].every(Boolean)).toBe(true);
    }
    for (const { style } of [...page.examples, ...page.related]) {
      expect(findStyleByLandingSlug(style)).toBeDefined();
    }
    for (const preset of [...page.prompts, page.actions.generate]) {
      expect(findStyleByLandingSlug(preset.style)).toBeDefined();
      expect(findStyleByLandingSlug(preset.style).generationAvailable).not.toBe(false);
      const url = new URL(generateHrefForUseCase(page.slug, preset), "https://www.qr-ai.co");
      expect(url.pathname).toBe("/generate");
      expect(Object.fromEntries(url.searchParams)).toEqual({
        style: preset.style,
        use_case: page.slug,
        ...(preset.text && { prompt: preset.text }),
      });
    }
  }
});
