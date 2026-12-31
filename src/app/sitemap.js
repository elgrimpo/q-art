import { stylesWithLandingPage } from "@/_utils/ImageStyles";
import { canonicalUseCaseUrl, useCases } from "@/_utils/useCases";

// Include lastmod only when the page has a reliably maintained content update date.
export default function sitemap() {
  const stylePages = stylesWithLandingPage().map((style) => ({
    url: `https://www.qr-ai.co/styles/${style.landingPage.slug}`,
    priority: 0.6,
  }));

  return [
    { url: "https://www.qr-ai.co/generate", priority: 1.0 },
    { url: "https://www.qr-ai.co/explore", priority: 0.9 },
    { url: "https://www.qr-ai.co/how-it-works", priority: 0.8 },
    { url: "https://www.qr-ai.co/pricing", priority: 0.8 },
    { url: "https://www.qr-ai.co/faq", priority: 0.7 },
    { url: "https://www.qr-ai.co/blog", priority: 0.6 },
    { url: "https://www.qr-ai.co/blog/qr-code-that-looks-like-art", priority: 0.7 },
    { url: "https://www.qr-ai.co/blog/are-artistic-qr-codes-scannable", priority: 0.7 },
    ...stylePages,
    ...useCases.map(({ slug }) => ({ url: canonicalUseCaseUrl(slug) })),
    { url: "https://www.qr-ai.co/privacy", priority: 0.3 },
    { url: "https://www.qr-ai.co/terms", priority: 0.3 },
  ];
}
