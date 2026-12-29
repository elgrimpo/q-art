import Link from "next/link";
import Image from "next/image";
import { Box, Typography, Button } from "@mui/material";
import ArrowOutwardOutlined from "@mui/icons-material/ArrowOutwardOutlined";
import { palette } from "@/_styles/palette";
import { STYLE_ICONS as ICONS } from "@/_utils/styleIcons";
import BackButton from "./BackButton";
import BackLink from "./BackLink";
import PerfectForGrid from "./PerfectForGrid";

function AccentHeading({ lines, accent }) {
  const [line1, line2] = lines;
  const parts = accent ? line2.split(accent) : [line2];
  return (
    <Typography
      component="h1"
      variant="h1"
      sx={{
        fontSize: { xs: "2.5rem", md: "3.5rem" },
        fontWeight: 900,
        fontFamily: "var(--font-inter), Inter, sans-serif",
        letterSpacing: "-0.02em",
        lineHeight: 1.05,
        mb: 2,
      }}
    >
      {line1}{" "}
      <br />
      {parts.map((part, i) => (
        <span key={i}>
          {part}
          {i < parts.length - 1 && (
            <Box component="span" sx={{ color: "primary.main" }}>
              {accent}
            </Box>
          )}
        </span>
      ))}
    </Typography>
  );
}

export default function RichLandingLayout({
  headingLines, headingAccent, intro, hero, highlights, galleryTitle, gallery,
  prompts, perfectFor, actions, children,
}) {
  return (
    <Box sx={{ maxWidth: "1120px", mx: "auto" }}>
      <Box
        sx={{
          position: "relative",
          borderRadius: 3,
          overflow: "hidden",
          minHeight: { xs: 480, md: 400 },
          mb: 8,
          backgroundColor: "background.default",
          // The page Container pads xs screens by 16px (spacing(2)) but the
          // navbar only insets by 8px (0.5rem) below the sm breakpoint, so
          // the hero reads narrower than the navbar above it. Bleed out by
          // the 8px difference on each side until navbar padding grows to
          // match the Container's at sm.
          mx: { xs: -1, sm: 0 },
        }}
      >
        <BackButton />

        <Box
          sx={{
            position: "absolute",
            top: 0,
            right: 0,
            bottom: 0,
            width: { xs: "100%", md: "70%" },
          }}
        >
          <Box
            component={Image}
            src={hero.src}
            alt={hero.alt}
            fill
            priority
            sizes="(max-width: 900px) 100vw, 650px"
            sx={{
              objectFit: { xs: "contain", sm: "cover" },
              objectPosition: "right top",
            }}
          />
        </Box>

        {/* Fade the artwork into a readable background behind the hero copy. */}
        <Box
          sx={{
            position: "absolute",
            inset: 0,
            zIndex: 1,
            width: {
              xs: "100%",
              md: "75%"
            },
            background: {
              xs: `linear-gradient(0deg, ${palette.background.default} 46%, rgba(22,22,22,0) 82%)`,
              md: `linear-gradient(90deg, ${palette.background.default} 50%, rgba(22,22,22,0) 100%)`,
            },
          }}
        />

        <Box
          sx={{
            position: "relative",
            zIndex: 2,
            maxWidth: { xs: "100%", md: "55%" },
            p: { xs: 3, md: 6 },
            pt: { xs: "270px", md: 6 },
            textAlign: { xs: "center", md: "left" },
          }}
        >
          <BackLink />

          <AccentHeading lines={headingLines} accent={headingAccent} />

          <Typography
            component="p"
            sx={{ mb: 3, color: "text.secondary", fontSize: "1.1rem", lineHeight: 1.7, maxWidth: 480 }}
          >
            {intro}
          </Typography>

          <Button
            component={Link}
            href={actions.generate.href}
            variant="contained"
            size="large"
            endIcon={<ArrowOutwardOutlined />}
            sx={{ mb: 3 }}
          >
            {actions.generate.label}
          </Button>

          <Box
            sx={{
              display: "flex",
              flexWrap: "wrap",
              gap: 3,
              justifyContent: { xs: "center", md: "flex-start" },
            }}
          >
            {highlights.map((f) => {
              const Icon = ICONS[f.icon];
              return (
                <Box key={f.label} sx={{ display: "flex", alignItems: "center", gap: 1, maxWidth: 140 }}>
                  {Icon && <Icon sx={{ color: "primary.main", fontSize: 20, flexShrink: 0 }} />}
                  <Typography sx={{ fontSize: "0.8rem", color: "text.secondary", lineHeight: 1.3, textAlign: "left" }}>
                    {f.label}
                  </Typography>
                </Box>
              );
            })}
          </Box>
        </Box>
      </Box>

      {/* Examples */}
      <Box sx={{ mb: 8 }}>
        <Typography variant="h2" sx={{ fontSize: { xs: "1.3rem", md: "1.6rem" }, mb: 3 }}>
          {galleryTitle}
        </Typography>
        {gallery}
      </Box>

      {/* Prompt ideas */}
      <Box
        sx={{
          mb: 8,
          p: { xs: 3, md: 5 },
          borderRadius: 3,
          backgroundColor: "background.paper",
          border: "1px solid",
          borderColor: "divider",
        }}
      >
        <Typography variant="h2" sx={{ fontSize: { xs: "1.3rem", md: "1.6rem" }, mb: 3 }}>
          Best Prompt Ideas
        </Typography>
        <Box sx={{ display: "flex", flexWrap: "wrap", gap: 1.5, mb: 3 }}>
          {prompts.map(({ label, href }) => (
            <Link
              key={label}
              href={href}
              style={{ textDecoration: "none" }}
            >
              <Box
                sx={{
                  px: 2.5,
                  py: 1.2,
                  borderRadius: 999,
                  border: "1px solid",
                  borderColor: "primary.main",
                  color: "text.secondary",
                  fontSize: "0.9rem",
                  transition: "background-color 0.15s ease, color 0.15s ease",
                  "&:hover": {
                    backgroundColor: "primary.main",
                    color: "primary.contrastText",
                  },
                }}
              >
                {label}
              </Box>
            </Link>
          ))}
        </Box>
      </Box>

      <Box sx={{ mb: 8 }}>
        <Typography variant="h2" sx={{ fontSize: { xs: "1.3rem", md: "1.6rem" }, mb: 3 }}>
          Perfect For
        </Typography>
        <PerfectForGrid perfectFor={perfectFor} />
      </Box>

      {children}

      {/* Bottom CTA */}
      <Box
        sx={{
          mt: 6,
          p: { xs: 4, md: 6 },
          borderRadius: 3,
          background: "linear-gradient(135deg, rgba(112,225,149,0.14), rgba(112,225,149,0.02))",
          border: "1px solid",
          borderColor: "divider",
          display: "flex",
          flexWrap: "wrap",
          alignItems: "center",
          justifyContent: "space-between",
          gap: 3,
        }}
      >
        <Box>
          <Typography variant="h3" component="h2" sx={{ fontSize: { xs: "1.3rem", md: "1.5rem" }, mb: 1 }}>
            {actions.heading}
          </Typography>
          <Typography sx={{ color: "text.secondary" }}>
            {actions.description}
          </Typography>
        </Box>
        <Box
          sx={{
            display: "flex",
            flexWrap: "wrap",
            alignItems: "center",
            gap: 1.5,
          }}
        >
          <Button component={Link} href={actions.generate.href} variant="contained" size="large" endIcon={<ArrowOutwardOutlined />}>
            {actions.generate.label}
          </Button>
          <Button component={Link} href={actions.explore.href} variant="outlined" size="large">
            {actions.explore.label}
          </Button>
        </Box>
      </Box>
    </Box>
  );
}
