import { Box, Typography } from "@mui/material";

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
      </Box>
      <ExploreGallery initialImages={initialImages} />
    </Box>
  );
}
