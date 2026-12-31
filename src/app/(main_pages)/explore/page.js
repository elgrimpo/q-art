import { Box, Typography } from "@mui/material";

import StylePageLink from "@/_components/StylePageLink";
import { styleDisplayName, stylesWithLandingPage } from "@/_utils/ImageStyles";
import ExploreGallery from "./ExploreGallery";
import { getFeaturedImages } from "./featuredImages";

// Fetch at request time so the build does not need a running backend.
export const revalidate = 0;

export default async function ExplorePage() {
  const initialImages = await getFeaturedImages(1).catch(() => null);

  return (
    <Box component="main" sx={{ padding: { xs: "4.7rem 0.5rem", sm: "5rem 1rem" } }}>
      <Box component="header" sx={{ mb: 3, px: { xs: 1, sm: 0 } }}>
        <Typography component="h1" variant="h4" sx={{ mb: 1 }}>
          Explore AI QR Code Art
        </Typography>
        <Typography sx={{ maxWidth: "65ch" }}>
          Browse featured QR codes made with QR AI. Open any design to see its
          art style and the prompt behind it.
        </Typography>
        <Box component="nav" aria-label="QR code styles" sx={{ mt: 2 }}>
          <Typography component="h2" variant="subtitle1" sx={{ mb: 0.5 }}>
            Browse by art style
          </Typography>
          <Box component="ul" sx={{
            display: "flex", flexWrap: "wrap", columnGap: 2, rowGap: 1,
            listStyle: "none", p: 0, m: 0,
            "& a": { color: "primary.main" },
          }}>
            {stylesWithLandingPage().map((style) => (
              <li key={style.id}>
                <StylePageLink slug={style.landingPage.slug} placement="explore_gallery">
                  {styleDisplayName(style)} QR codes
                </StylePageLink>
              </li>
            ))}
          </Box>
        </Box>
      </Box>
      <ExploreGallery initialImages={initialImages} />
    </Box>
  );
}
