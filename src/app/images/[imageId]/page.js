import React from "react";
import { Box } from "@mui/material";
import { redirect } from "next/navigation";

import { getImageById } from "@/_utils/ImagesUtils";
import { getUserInfo } from "@/_utils/userUtils";
import ImageDetailContent from "./ImageDetailContent";

export const dynamic = "force-dynamic";

export async function generateMetadata({ params }) {
  const { imageId } = params;
  const image = await getImageById(imageId);

  if (!image.is_shared || !image.watermarked_image_url) {
    return { title: "QR AI", robots: { index: false, follow: false } };
  }
  const preview = `/api/images/preview/${image._id}`;
  return {
    title: "QR AI",
    description: "Generate Art with QR Codes",
    robots: { index: false, follow: true },
    twitter: {
      card: "summary_large_image",
      title: "QR AI",
      description: "Generate Art with QR Codes",
      images: [preview],
    },
    openGraph: {
      images: [preview],
      title: "QR AI",
      description: "Generate Art with QR Codes",
      url: `https://www.qr-ai.co/images/${imageId}`,
    },
  };
}

export default async function ImagePage({ params }) {
  const { imageId } = params;
  const image = await getImageById(imageId);
  const user = await getUserInfo();

  const customDeleteAction = async () => {
    "use server";
    redirect("/explore");
  };

  const userProp = user
    ? { _id: user._id, is_guest: user.is_guest || false, ...user }
    : null;

  return (
    <Box sx={{ minHeight: "100vh", bgcolor: "#161616" }}>
      <Box
        sx={{
          maxWidth: "1600px",
          mx: "auto",
          px: { xs: 2, md: 4 },
          pt: { xs: 2, sm: 3.5 },
          pb: 10,
        }}
      >
        <ImageDetailContent
          image={image}
          user={userProp}
          customDeleteAction={customDeleteAction}
          // Clamp the image to roughly one viewport (fixed navbar + this
          // page's own top/bottom chrome) so a tall portrait image doesn't
          // force scrolling just to see the whole thing, matching the modal.
          imageMaxHeight={{ md: "calc(100vh - 160px)" }}
        />
      </Box>
    </Box>
  );
}
