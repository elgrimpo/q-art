"use client";

import { useRef } from "react";
import Link from "next/link";
import Image from "next/image";
import { Box, Typography, IconButton } from "@mui/material";
import ChevronLeftIcon from "@mui/icons-material/ChevronLeft";
import ChevronRightIcon from "@mui/icons-material/ChevronRight";
import { palette } from "@/_styles/palette";
import { generateCarouselCards } from "@/_utils/useCases";
import { trackCreatorEvent } from "@/_utils/creatorAnalytics";
import { STYLE_ICONS } from "@/_utils/styleIcons";

const cards = generateCarouselCards();

export default function UseCasesCarousel() {
  const scrollRef = useRef(null);
  const drag = useRef(null);
  const dragged = useRef(false);

  const startDrag = (event) => {
    dragged.current = false;
    if (event.pointerType !== "mouse" || event.button !== 0) return;
    drag.current = { id: event.pointerId, x: event.clientX, left: event.currentTarget.scrollLeft };
  };

  const moveDrag = (event) => {
    const start = drag.current;
    if (start?.id !== event.pointerId) return;
    const distance = event.clientX - start.x;
    if (!dragged.current && Math.abs(distance) < 8) return;
    const row = event.currentTarget;
    if (!dragged.current) {
      row.setPointerCapture(event.pointerId);
      row.style.scrollSnapType = "none";
      dragged.current = true;
    }
    row.scrollLeft = start.left - distance;
  };

  const endDrag = (event) => {
    if (drag.current?.id !== event.pointerId) return;
    drag.current = null;
    event.currentTarget.style.scrollSnapType = "";
  };

  const scrollByAmount = (dir) => {
    const el = scrollRef.current;
    if (!el) return;
    const maxScroll = el.scrollWidth - el.clientWidth;
    const atEnd = el.scrollLeft >= maxScroll - 4;
    const atStart = el.scrollLeft <= 4;

    if (dir > 0 && atEnd) {
      el.scrollTo({ left: 0, behavior: "smooth" });
    } else if (dir < 0 && atStart) {
      el.scrollTo({ left: maxScroll, behavior: "smooth" });
    } else {
      el.scrollBy({ left: dir * el.clientWidth * 0.8, behavior: "smooth" });
    }
  };

  return (
    <Box component="section" sx={{ mt: { xs: 8, lg: 12 }, width: "100%" }}>
      {/* Heading */}
      <Box sx={{ textAlign: "center", px: 2, mb: { xs: 5, lg: 6 } }}>
        <Typography
          variant="h2"
          sx={{ fontSize: { xs: "2rem", sm: "2.75rem", md: "3.5rem" }, lineHeight: 1.1 }}
        >
          Made to be seen.
          <br />
          Made to be scanned.
        </Typography>
        <Typography
          variant="h2"
          sx={{
            color: "primary.main",
            fontSize: { xs: "2rem", sm: "2.75rem", md: "3.5rem" },
            lineHeight: 1.1,
          }}
        >
          Made to inspire.
        </Typography>
        <Typography
          variant="subtitle1"
          sx={{ mt: 2, color: "text.secondary", maxWidth: 480, mx: "auto" }}
        >
          From city streets to special moments,
          <br />
          Scanvas QR art fits everywhere.
        </Typography>
      </Box>

      {/* Scrollable row */}
      <Box sx={{ position: "relative" }}>
        <IconButton
          onClick={() => scrollByAmount(-1)}
          aria-label="Previous"
          sx={{
            position: "absolute",
            left: { xs: 4, md: 16 },
            top: "50%",
            transform: "translateY(-50%)",
            zIndex: 10,
            bgcolor: "rgba(0,0,0,0.45)",
            color: "primary.main",
            border: `0.5px solid ${palette.primary.main}`,
            width: { xs: 36, md: 48 },
            height: { xs: 36, md: 48 },
            "&:hover": { bgcolor: "rgba(0,0,0,0.7)" },
          }}
        >
          <ChevronLeftIcon />
        </IconButton>

        <IconButton
          onClick={() => scrollByAmount(1)}
          aria-label="Next"
          sx={{
            position: "absolute",
            right: { xs: 4, md: 16 },
            top: "50%",
            transform: "translateY(-50%)",
            zIndex: 10,
            bgcolor: "rgba(0,0,0,0.45)",
            color: "primary.main",
            border: `0.5px solid ${palette.primary.main}`,
            width: { xs: 36, md: 48 },
            height: { xs: 36, md: 48 },
            "&:hover": { bgcolor: "rgba(0,0,0,0.7)" },
          }}
        >
          <ChevronRightIcon />
        </IconButton>

        <Box
          ref={scrollRef}
          onPointerDown={startDrag}
          onPointerMove={moveDrag}
          onPointerUp={endDrag}
          onPointerCancel={endDrag}
          onPointerLeave={(event) => {
            if (!dragged.current) endDrag(event);
          }}
          onLostPointerCapture={endDrag}
          onDragStart={(event) => event.preventDefault()}
          onClickCapture={(event) => {
            // Keyboard and assistive-technology clicks have no pointer click count.
            if (dragged.current && event.detail > 0) event.preventDefault();
          }}
          sx={{
            display: "flex",
            gap: 2,
            overflowX: "auto",
            overflowAnchor: "none",
            userSelect: "none",
            scrollSnapType: "x mandatory",
            px: { xs: "15%", sm: 3, md: 6 },
            scrollbarWidth: "none",
            "&::-webkit-scrollbar": { display: "none" },
          }}
        >
          {cards.map((card) => {
            const Icon = STYLE_ICONS[card.icon];
            return (
              <Box
                key={card.assetId}
                component={Link}
                href={card.href}
                prefetch={false}
                onClick={(event) => {
                  if (event.defaultPrevented) return;
                  trackCreatorEvent("Use Case Carousel Opened", { use_case: card.slug, card_id: card.assetId });
                }}
                sx={{
                  position: "relative",
                  flex: "0 0 auto",
                  width: { xs: "70%", sm: "50%", md: "30%" },
                  aspectRatio: "2/3",
                  borderRadius: "12px",
                  overflow: "hidden",
                  scrollSnapAlign: { xs: "center", sm: "start" },
                  cursor: "pointer",
                  "&:focus-visible": { outline: "2px solid", outlineColor: "primary.main", outlineOffset: -3 },
                  "&:focus-visible::after": {
                    content: '""', position: "absolute", inset: 2, borderRadius: "10px",
                    border: "2px solid", borderColor: "primary.main", pointerEvents: "none",
                  },
                }}
              >
                <Image
                  src={card.image}
                  alt=""
                  fill
                  unoptimized
                  style={{ objectFit: "cover" }}
                  sizes="(max-width: 600px) 70vw, (max-width: 900px) 50vw, 30vw"
                />
                <Box
                  sx={{
                    position: "absolute",
                    bottom: 0,
                    left: 0,
                    right: 0,
                    background:
                      "linear-gradient(0deg, rgba(0,0,0,0.88) 0%, rgba(0,0,0,0.5) 55%, transparent 100%)",
                    px: 1.5,
                    pb: 1.5,
                    pt: 4,
                  }}
                >
                  <Box sx={{ display: "flex", alignItems: "center", gap: 0.5, mb: 0.5 }}>
                    {Icon && (
                      <Icon sx={{ color: "primary.main", fontSize: 14 }} />
                    )}
                    <Typography
                      variant="overline"
                      sx={{
                        color: "primary.main",
                        fontSize: "0.6rem",
                        letterSpacing: "0.08em",
                        lineHeight: 1,
                      }}
                    >
                      {card.title}
                    </Typography>
                  </Box>
                  <Typography
                    variant="body2"
                    sx={{ color: "white", fontWeight: 500, fontSize: "0.75rem" }}
                  >
                    {card.description}
                  </Typography>
                </Box>
              </Box>
            );
          })}
        </Box>
      </Box>

    </Box>
  );
}
