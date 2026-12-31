import Link from "next/link";
import Image from "next/image";
import { notFound } from "next/navigation";
import { Box, Typography, Button } from "@mui/material";
import {
  stylesWithLandingPage,
  findStyleByLandingSlug,
  isRichLandingPage,
  styleDisplayName,
} from "@/_utils/ImageStyles";
import { getImages } from "@/_utils/ImagesUtils";
import ExamplesCarousel from "./ExamplesCarousel";
import RichLandingLayout from "./RichLandingLayout";

export function generateStaticParams() {
  return stylesWithLandingPage().map((s) => ({ slug: s.landingPage.slug }));
}

export function generateMetadata({ params }) {
  const style = findStyleByLandingSlug(params.slug);
  if (!style) return {};
  const lp = style.landingPage;
  const url = `https://www.qr-ai.co/styles/${lp.slug}`;
  const heading = lp.heading || `${lp.headingLines?.join(" ")}`;
  return {
    title: lp.metaTitle,
    description: lp.metaDescription,
    alternates: { canonical: url },
    openGraph: {
      title: heading,
      description: lp.metaDescription,
      url,
      siteName: "QR AI",
      type: "website",
      images: [{ url: style.image_url, width: 1024, height: 1024 }],
    },
  };
}

export default async function StylePage({ params }) {
  const style = findStyleByLandingSlug(params.slug);
  if (!style) notFound();

  const lp = style.landingPage;
  const rich = isRichLandingPage(lp);
  const otherStyle = stylesWithLandingPage().find(
    (s) => s.landingPage.slug !== lp.slug,
  );

  let examples = [];
  if (rich) {
    try {
      examples =
        (await getImages({
          image_style: style.title,
          scope: "public",
          images_per_page: 8,
        })) || [];
    } catch {
      examples = [];
    }
  }

  return rich ? (
    <RichStyleLayout style={style} lp={lp} examples={examples} />
  ) : (
    <SimpleStyleLayout style={style} lp={lp} otherStyle={otherStyle} />
  );
}

/* ---------------------------------------------------------------------- */
/*                            SIMPLE LAYOUT                                */
/* ---------------------------------------------------------------------- */
/* Used until a style has promptIdeas/perfectFor content written for it —  */
/* see ImageStyles.js. Thin, text-first, matches the site's other          */
/* marketing pages (faq, pricing, blog).                                   */

const h2 = { fontSize: "1.4rem", mb: 2, mt: 5 };
const p = { mb: 3, lineHeight: 1.8, color: "text.secondary" };

function SimpleStyleLayout({ style, lp, otherStyle }) {
  // See RichStyleLayout: visible copy uses the display name, so a style whose
  // internal title is trademark-sensitive (e.g. "Ghibli") never renders that
  // name. No style currently uses this layout, but keep it symmetric.
  const displayTitle = styleDisplayName(style);
  return (
    <Box sx={{ maxWidth: "760px", mx: "auto" }}>
      <Typography
        component="h1"
        variant="h1"
        sx={{ fontSize: { xs: "2rem", md: "2.6rem" }, mb: 2, lineHeight: 1.2 }}
      >
        {lp.heading}
      </Typography>
      <Typography
        component="p"
        sx={{ mb: 4, color: "text.secondary", fontSize: "1.1rem", lineHeight: 1.8 }}
      >
        {lp.intro}
      </Typography>

      <Box
        sx={{
          mb: 2,
          maxWidth: 420,
          mx: "auto",
          borderRadius: 2,
          overflow: "hidden",
          border: "1px solid",
          borderColor: "divider",
        }}
      >
        <Image
          src={style.image_url}
          alt={`Example ${displayTitle} style AI-generated QR code`}
          width={800}
          height={800}
          priority
          sizes="(max-width: 460px) 100vw, 420px"
          style={{ width: "100%", height: "auto", display: "block" }}
        />
      </Box>

      <Box sx={{ textAlign: "center", mb: 6, mt: 3 }}>
        <Link href={`/generate?style=${lp.slug}`} passHref>
          <Button variant="contained" size="large">
            Generate a {displayTitle} QR code — free
          </Button>
        </Link>
      </Box>

      <Typography variant="h2" color="primary" sx={h2}>
        Why {displayTitle}?
      </Typography>
      <Box
        component="ul"
        sx={{ pl: 3, mb: 3, color: "text.secondary", "& li": { mb: 1.5, lineHeight: 1.8 } }}
      >
        {lp.why.map((line) => (
          <li key={line}>{line}</li>
        ))}
      </Box>

      <Typography variant="h2" color="primary" sx={h2}>
        Where it works well
      </Typography>
      <Box
        component="ul"
        sx={{ pl: 3, mb: 3, color: "text.secondary", "& li": { mb: 1.5, lineHeight: 1.8 } }}
      >
        {lp.useCases.map((line) => (
          <li key={line}>{line}</li>
        ))}
      </Box>

      <Typography component="p" sx={p}>
        Every QR AI style uses the same error-correction and ControlNet
        guidance under the hood, so a {displayTitle} code scans exactly like
        any other. See{" "}
        <Link
          href="/blog/are-artistic-qr-codes-scannable"
          style={{ color: "#70E195" }}
        >
          our scannability guide
        </Link>{" "}
        for the details.
      </Typography>

      {otherStyle && (
        <Typography component="p" sx={{ ...p, mb: 6 }}>
          Prefer a different look?{" "}
          <Link
            href={`/styles/${otherStyle.landingPage.slug}`}
            style={{ color: "#70E195" }}
          >
            Try the {otherStyle.title} style →
          </Link>
        </Typography>
      )}

      <Box
        sx={{
          textAlign: "center",
          py: 5,
          borderTop: "1px solid",
          borderColor: "divider",
        }}
      >
        <Link href={`/generate?style=${lp.slug}`} passHref>
          <Button variant="contained" size="large">
            Try it free — no sign-up required
          </Button>
        </Link>
      </Box>
    </Box>
  );
}

function RichStyleLayout({ style, lp, examples }) {
  const canGenerate = style.generationAvailable !== false;
  const href = canGenerate ? `/generate?style=${lp.slug}` : "/generate";
  const displayTitle = styleDisplayName(style);

  return (
    <RichLandingLayout
      headingLines={lp.headingLines}
      headingAccent={lp.headingAccent}
      intro={lp.intro}
      hero={{ src: style.image_url, alt: `Example ${displayTitle} style AI-generated QR code` }}
      highlights={lp.features}
      galleryTitle={`${displayTitle} QR Code Examples`}
      gallery={<ExamplesCarousel initialExamples={examples} styleTitle={displayTitle} caption={lp.exampleCaption} />}
      prompts={lp.promptIdeas.map((label) => ({
        label,
        href: `${href}${canGenerate ? "&" : "?"}prompt=${encodeURIComponent(label)}`,
      }))}
      perfectFor={lp.perfectFor}
      actions={{
        heading: `Ready to create your ${displayTitle.toLowerCase()} QR code?`,
        description: "Turn links into living art — scannable, and beautifully styled.",
        generate: { href, label: canGenerate ? "Generate with this style" : "Choose a style" },
        explore: { href: "/explore", label: "Explore examples" },
      }}
    />
  );
}
