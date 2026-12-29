import Image from "next/image";
import Link from "next/link";
import { notFound } from "next/navigation";
import { Box, Typography } from "@mui/material";
import { findStyleByLandingSlug, styleDisplayName } from "@/_utils/ImageStyles";
import {
  findUseCase,
  stockAsset,
  styleGalleryImage,
  canonicalUseCaseUrl,
  generateHrefForUseCase,
  useCases,
} from "@/_utils/useCases";
import HorizontalScroller from "../../styles/[slug]/HorizontalScroller";
import RichLandingLayout from "../../styles/[slug]/RichLandingLayout";

export const dynamicParams = false;

export function generateStaticParams() {
  return useCases.map(({ slug }) => ({ slug }));
}

export function generateMetadata({ params }) {
  const page = findUseCase(params.slug);
  if (!page) return {};
  const url = canonicalUseCaseUrl(page.slug);

  return {
    title: page.title,
    description: page.description,
    alternates: { canonical: url },
    openGraph: {
      title: page.title,
      description: page.description,
      url,
      siteName: "QR AI",
      type: "website",
      images: [{ url: styleGalleryImage(page.hero), alt: page.examples.find(({ assetId }) => assetId === page.hero).alt }],
    },
  };
}

function UseCaseGallery({ examples }) {
  return (
    <>
      <Typography variant="body2" sx={{ color: "text.secondary", mb: 2 }}>
        Open a QR image at full size to try a scan.
      </Typography>
      <HorizontalScroller>
        {examples.map(({ assetId, style, alt, caption, destination }) => {
          const source = styleGalleryImage(assetId);
          const styleName = styleDisplayName(findStyleByLandingSlug(style));
          return (
            <Box
              component="figure"
              key={assetId}
              sx={{
                m: 0,
                width: { xs: "min(85%, 340px)", sm: 410 },
                flex: "0 0 auto",
                overflow: "hidden",
                borderRadius: "12px",
                border: "0.5px solid",
                borderColor: "primary.main",
                bgcolor: "background.paper",
              }}
            >
              <Box
                component="a"
                href={source}
                aria-label={`View full-size ${styleName} QR code: ${alt}`}
                sx={{
                  display: "block",
                  position: "relative",
                  aspectRatio: "1",
                  "&:focus-visible": { outline: "2px solid", outlineColor: "primary.main", outlineOffset: -4, zIndex: 1 },
                }}
              >
                <Image
                  src={source}
                  alt={alt}
                  fill
                  unoptimized
                  sizes="(max-width: 600px) 85vw, 410px"
                  style={{ objectFit: "contain" }}
                />
              </Box>
              <Typography component="figcaption" variant="body2" sx={{ px: 1.5, py: 1, color: "text.secondary" }}>
                {caption}. Scans to {destination}.{" "}
                <Link href={`/styles/${style}`}>{styleName} style</Link>
              </Typography>
            </Box>
          );
        })}
      </HorizontalScroller>
    </>
  );
}

export default function UseCasePage({ params }) {
  const page = findUseCase(params.slug);
  if (!page) notFound();

  const hero = page.examples.find(({ assetId }) => assetId === page.hero);
  return (
    <RichLandingLayout
      headingLines={page.heading}
      headingAccent="QR"
      intro={page.intro}
      hero={{ src: styleGalleryImage(hero.assetId), alt: hero.alt }}
      highlights={page.highlights}
      galleryTitle={page.galleryTitle}
      gallery={<UseCaseGallery examples={page.examples} />}
      prompts={page.prompts.map((prompt) => ({
        label: prompt.text,
        href: generateHrefForUseCase(page.slug, prompt),
      }))}
      perfectFor={page.perfectFor.map((card) => ({ ...stockAsset(card.assetId), ...card }))}
      actions={{
        ...page.actions,
        generate: { ...page.actions.generate, href: generateHrefForUseCase(page.slug, page.actions.generate) },
      }}
    >
      <Box component="section" sx={{ maxWidth: 760, mb: 8 }}>
        <Typography variant="h2" sx={{ fontSize: { xs: "1.3rem", md: "1.6rem" }, mb: 2 }}>
          {page.guidance.heading}
        </Typography>
        <Box component="ol" sx={{ pl: 3, color: "text.secondary", "& li": { mb: 1.5, lineHeight: 1.8 } }}>
          {page.guidance.steps.map((step) => <li key={step}>{step}</li>)}
        </Box>
        <Link href="/blog/are-artistic-qr-codes-scannable">Read the QR scannability guide</Link>
        <Typography variant="h2" sx={{ fontSize: { xs: "1.3rem", md: "1.6rem" }, mt: 4, mb: 2 }}>
          Related styles
        </Typography>
        <Box component="ul" sx={{ pl: 3, "& li": { mb: 1 } }}>
          {page.related.map(({ style, label }) => (
            <li key={style}><Link href={`/styles/${style}`}>{label}</Link></li>
          ))}
        </Box>
      </Box>
    </RichLandingLayout>
  );
}
