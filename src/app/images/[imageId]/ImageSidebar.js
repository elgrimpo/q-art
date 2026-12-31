"use client";

import React, { useState, useEffect, useRef } from "react";
import {
  List,
  ListItemText,
  Typography,
  Box,
  Stack,
  CircularProgress,
  Card,
  Button,
  Chip,
  IconButton,
  Menu,
  MenuItem,
  ListItemIcon,
  Divider,
} from "@mui/material";
import dayjs from "dayjs";
import useMediaQuery from "@mui/material/useMediaQuery";
import { useRouter } from "next/navigation";
import theme from "@/_styles/theme";
import { palette } from "@/_styles/palette";
import DoneIcon from "@mui/icons-material/Done";
import LinkIcon from "@mui/icons-material/Link";
import ContentCopyIcon from "@mui/icons-material/ContentCopy";
import MoreVertIcon from "@mui/icons-material/MoreVert";
import BookmarkIcon from "@mui/icons-material/Bookmark";
import BookmarkBorderIcon from "@mui/icons-material/BookmarkBorder";
import DeleteOutlineIcon from "@mui/icons-material/DeleteOutline";
import DownloadIcon from "@mui/icons-material/Download";

import DeleteButton from "@/_components/actions/DeleteButton";
import CopyButton from "@/_components/actions/CopyButton";
import LikeButton from "@/_components/actions/LikeButton";
import UnlockButton from "@/_components/actions/UnlockButton";
import ShareButton from "@/_components/actions/ShareButton";
import GuestSignupPrompt from "./GuestSignupPrompt";
import IteratePanel from "./IteratePanel";
import AdminImageInfoDialog from "./AdminImageInfoDialog";
import InfoOutlinedIcon from "@mui/icons-material/InfoOutlined";
import { useStore } from "@/store";
import { unlockImage, bookmarkImage, deleteImage } from "@/_utils/ImagesUtils";
import * as amplitude from "@amplitude/analytics-browser";
import { creatorImageProperties, trackCreatorEvent } from "@/_utils/creatorAnalytics";
import { EVENTS, trackUnlockRevenue } from "@/_utils/analytics";

const SCANNABILITY_LEVELS = [
  { min: 90, label: "Excellent", color: "#4A8C5C" },
  { min: 80, label: "Good",      color: "#8BC989" },
  { min: 70, label: "Fair",      color: "#D4B44A" },
  { min: 40, label: "Poor",      color: "#D97B7B" },
  { min: 0,  label: "Unscannable", color: "#8B2020" },
];

function getScannability(score) {
  return SCANNABILITY_LEVELS.find((l) => score >= l.min) ?? SCANNABILITY_LEVELS[4];
}

/* Ring widget ported from mycodes/ImagesCard.js — larger, with the label set beside it instead of below */
function ScannabilityRing({ score, diameter = 40 }) {
  if (score == null) return null;
  const pct = Math.round(score);
  const { label, color } = getScannability(score);
  const innerDiameter = diameter - Math.round(diameter / 6);
  const scoreFontSize = 14;

  return (
    <Box sx={{ display: "flex", alignItems: "center", gap: "12px" }}>
      <Box
        sx={{
          flexShrink: 0,
          position: "relative",
          width: diameter,
          height: diameter,
          borderRadius: "50%",
          background: `conic-gradient(${color} 0% ${pct}%, ${palette.background.elevated} ${pct}% 100%)`,
          display: "flex",
          alignItems: "center",
          justifyContent: "center",
        }}
      >
        <Box
          sx={{
            position: "absolute",
            width: innerDiameter,
            height: innerDiameter,
            borderRadius: "50%",
            bgcolor: "background.default",
            display: "flex",
            alignItems: "center",
            justifyContent: "center",
          }}
        >
          <Typography sx={{ fontSize: `${scoreFontSize}px`, fontWeight: 800, color, lineHeight: 1 }}>
            {pct}
          </Typography>
        </Box>
      </Box>
      <Box sx={{ lineHeight: 1.25 }}>
        <Typography sx={{ display: "block", fontSize: "15px", fontWeight: 700, fontFamily: "Roboto Serif, Georgia, serif", color }}>
          {label}
        </Typography>
        <Typography sx={{ display: "block", fontSize: "15px", fontWeight: 700, fontFamily: "Roboto Serif, Georgia, serif", color }}>
          scannability
        </Typography>
      </Box>
    </Box>
  );
}

export default function ImageSidebar({
  image,
  user,
  customDeleteAction,
  customLikeAction,
  showActions = true,
}) {
  const isMobile = useMediaQuery(theme.breakpoints.down("md"));
  const { openAlert } = useStore();
  const router = useRouter();
  const isOwner = !!user?._id && user._id === image?.user_id;
  const isAdmin = !!user?.is_admin;
  const isGuestUser = !user?._id || user?.is_guest;

  const [stripeReturn, setStripeReturn] = useState(null);
  const stripeSessionId = stripeReturn?.imageId === image?._id ? stripeReturn?.sessionId : null;
  const [justGenerated, setJustGenerated] = useState(false);
  const [unlockingImageId, setUnlockingImageId] = useState(null);
  const unlocking = unlockingImageId === image?._id;
  const [currentImage, setCurrentImage] = useState(image);
  const [promptCopied, setPromptCopied] = useState(false);
  const [iterateOpen, setIterateOpen] = useState(false);
  const [iterateActive, setIterateActive] = useState(false);
  const [menuAnchor, setMenuAnchor] = useState(null);
  const [featured, setFeatured] = useState(!!image?.featured);
  const [infoDialogOpen, setInfoDialogOpen] = useState(false);
  useEffect(() => {
    setIterateOpen(false);
    setIterateActive(false);
  }, [image?._id]);

  useEffect(() => {
    setCurrentImage(image);
  }, [image]);

  useEffect(() => {
    const params = new URLSearchParams(window.location.search);
    const sessionId = params.get("stripe_session_id");
    setStripeReturn(sessionId && { imageId: image?._id, sessionId });
    setJustGenerated(params.get("justGenerated") === "true");

    if (params.get("canceled") === "true" && currentImage?._id) {
      const abandonKey = `qrai_abandoned_${currentImage._id}`;
      let alreadyTracked = false;
      try { alreadyTracked = window.sessionStorage.getItem(abandonKey) === "1"; }
      catch { alreadyTracked = false; }
      if (!alreadyTracked) {
        trackCreatorEvent(EVENTS.PURCHASE_ABANDONED, creatorImageProperties(currentImage));
        try { window.sessionStorage.setItem(abandonKey, "1"); }
        catch { /* ignore */ }
      }
    }
  }, [image?._id]); // eslint-disable-line react-hooks/exhaustive-deps

  const pendingUnlock = isOwner && currentImage?._id === image?._id &&
    !!(stripeSessionId || currentImage?.unlock_pending);
  const unlockInFlight = useRef(null);
  const prepareHd = async () => {
    const imageId = currentImage?._id;
    if (!pendingUnlock || currentImage?.unlocked || unlockInFlight.current === imageId) return;
    unlockInFlight.current = imageId;
    setUnlockingImageId(imageId);
    try {
      const updatedImage = await unlockImage(imageId, stripeSessionId);
      if (updatedImage?.state === "PaymentProcessing") {
        openAlert("info", "Your payment is processing. Check My Codes later for your HD image.");
        return;
      }
      if (updatedImage?.state === "PaymentReview") {
        openAlert("info", "Your payment needs review. Please contact support before trying again.");
        return;
      }
      trackUnlockRevenue(imageId, currentImage.generation_job_id);
      setCurrentImage((shown) => shown?._id === imageId ? updatedImage : shown);
      router.refresh();
    } catch {
      trackCreatorEvent(EVENTS.PURCHASE_FAILED, { ...creatorImageProperties(currentImage), stage: "fulfillment" });
      openAlert("error", "HD image preparation is pending. Please try again.");
    } finally {
      if (unlockInFlight.current === imageId) {
        unlockInFlight.current = null;
        setUnlockingImageId(null);
      }
    }
  };

  useEffect(() => {
    prepareHd();
  }, [image?._id, pendingUnlock, stripeSessionId]); // eslint-disable-line react-hooks/exhaustive-deps

  const unlockAction = pendingUnlock ? (
    <Button variant="contained" onClick={prepareHd}>Retry HD preparation</Button>
  ) : <UnlockButton image={currentImage} isAdmin={isAdmin} />;

  if (isOwner && justGenerated && isGuestUser) {
    return <GuestSignupPrompt />;
  }

  const hasScore = currentImage?.scannability_score != null;
  const score = currentImage?.scannability_score ?? 0;
  const scannability = getScannability(score);
  const filledSegments = Math.min(5, Math.max(1, Math.round(score / 20)));
  const showUnlockCard = isOwner;

  const handleCopyPrompt = () => {
    if (currentImage?.prompt) {
      navigator.clipboard.writeText(currentImage.prompt);
      setPromptCopied(true);
      setTimeout(() => setPromptCopied(false), 2000);
    }
  };

  const handleMenuOpen = (e) => setMenuAnchor(e.currentTarget);
  const handleMenuClose = () => setMenuAnchor(null);

  const handleBookmark = async () => {
    handleMenuClose();
    const prev = featured;
    setFeatured(!prev);
    try {
      await bookmarkImage(image._id);
    } catch {
      setFeatured(prev);
      openAlert("error", "Could not update bookmark.");
    }
  };

  const triggerRouteDownload = (href) => {
    const a = document.createElement("a");
    a.href = href;
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);
  };

  const handleDownloadWatermarked = () => {
    handleMenuClose();
    if (!currentImage?._id) return;
    triggerRouteDownload(`/api/admin/watermarked/${currentImage._id}`);
  };

  const handleDownloadOriginal = () => {
    handleMenuClose();
    if (!currentImage?._id) return;
    triggerRouteDownload(`/api/admin/original/${currentImage._id}`);
  };

  const handleAdminDelete = async () => {
    handleMenuClose();
    try {
      amplitude.track("Delete Image");
      const result = await deleteImage(currentImage._id);
      if (result?.blocked) return openAlert("info", result.blocked);
      openAlert("success", "Image deleted successfully");
      if (customDeleteAction) customDeleteAction();
    } catch {
      openAlert("error", "Error deleting image");
    }
  };

  /* -------------------------------------------------------------------------- */
  /*  MODAL MODE (showActions=true) — preserves existing layout                  */
  /* -------------------------------------------------------------------------- */
  if (showActions) {
    return (
      <Box
        sx={{
          flex: "1",
          padding: "3rem",
          minWidth: "300px",
          display: "flex",
          flexDirection: "column",
          justifyContent: "center",
          overflowY: { md: "scroll" },
          overflowX: "clip",
        }}
      >
        <div style={{ maxHeight: "100%" }}>
          {justGenerated && (
            <Typography variant="h3" color="text.secondary">
              Your QR Art is Ready!
            </Typography>
          )}

          <Stack
            direction="row"
            justifyContent={{ xs: "center", md: "left" }}
            alignItems="center"
            spacing={2}
            useFlexGap
            flexWrap="wrap"
            sx={{ mb: "1rem" }}
          >
            {!isGuestUser && (
              <LikeButton image={currentImage} user={user} customLikeAction={customLikeAction} />
            )}
            <ShareButton key={currentImage?._id} image={currentImage} canManage={isOwner && !isGuestUser} />
            {isOwner && (
              <DeleteButton image={currentImage} customDeleteAction={customDeleteAction} />
            )}
            {isOwner && <CopyButton image={currentImage} />}
            {isAdmin && (
              <>
                <IconButton
                  onClick={handleMenuOpen}
                  aria-label="Admin actions"
                  sx={{
                    width: "36px",
                    height: "36px",
                    color: "primary.main",
                    "&:hover": { bgcolor: "background.elevated" },
                  }}
                >
                  <MoreVertIcon />
                </IconButton>
                <Menu
                  anchorEl={menuAnchor}
                  open={Boolean(menuAnchor)}
                  onClose={handleMenuClose}
                  anchorOrigin={{ vertical: "bottom", horizontal: "right" }}
                  transformOrigin={{ vertical: "top", horizontal: "right" }}
                  PaperProps={{ sx: { bgcolor: "background.paper", color: "text.primary", minWidth: 220 } }}
                >
                  <MenuItem onClick={handleBookmark} disabled={!featured && !image?.is_shared}>
                    <ListItemIcon sx={{ color: featured ? "warning.main" : "primary.main" }}>
                      {featured ? <BookmarkIcon fontSize="small" /> : <BookmarkBorderIcon fontSize="small" />}
                    </ListItemIcon>
                    <Typography variant="body2">{featured ? "Remove from Explore" : "Add to Explore"}</Typography>
                  </MenuItem>
                  <Divider />
                  <MenuItem onClick={handleDownloadWatermarked}>
                    <ListItemIcon sx={{ color: "primary.main" }}>
                      <DownloadIcon fontSize="small" />
                    </ListItemIcon>
                    <Typography variant="body2">Download Watermarked</Typography>
                  </MenuItem>
                  <MenuItem onClick={handleDownloadOriginal}>
                    <ListItemIcon sx={{ color: "primary.main" }}>
                      <DownloadIcon fontSize="small" />
                    </ListItemIcon>
                    <Typography variant="body2">Download Original</Typography>
                  </MenuItem>
                  <Divider />
                  <MenuItem onClick={() => { handleMenuClose(); setInfoDialogOpen(true); }}>
                    <ListItemIcon sx={{ color: "primary.main" }}>
                      <InfoOutlinedIcon fontSize="small" />
                    </ListItemIcon>
                    <Typography variant="body2">View Info</Typography>
                  </MenuItem>
                  <Divider />
                  <MenuItem onClick={handleAdminDelete} sx={{ color: "error.main" }}>
                    <ListItemIcon sx={{ color: "error.main" }}>
                      <DeleteOutlineIcon fontSize="small" />
                    </ListItemIcon>
                    <Typography variant="body2">Delete</Typography>
                  </MenuItem>
                </Menu>
                <AdminImageInfoDialog
                  open={infoDialogOpen}
                  onClose={() => setInfoDialogOpen(false)}
                  imageId={currentImage?._id}
                />
              </>
            )}
          </Stack>

          {showUnlockCard && (
            <Card
              sx={{
                mb: 2,
                p: 2,
                borderRadius: 2,
                backgroundColor: "rgb(142, 245, 194)",
                border: "1px solid rgba(255,255,255,0.1)",
              }}
            >
              {!currentImage?.unlocked && !unlocking && (
                <>
                  <Typography variant="h5" color="text.secondary" sx={{ mb: 1.5 }}>
                    Unlock the HD version
                  </Typography>
                  <Stack direction="column" sx={{ mb: "1rem" }}>
                    <Stack direction="row" alignItems="center" spacing={0.5}>
                      <DoneIcon /><Typography>HD Image (2048px x 2048px)</Typography>
                    </Stack>
                    <Stack direction="row" alignItems="center" spacing={0.5}>
                      <DoneIcon /><Typography>Remove Watermark</Typography>
                    </Stack>
                    <Stack direction="row" alignItems="center" spacing={0.5}>
                      <DoneIcon /><Typography>Unlock once, download forever</Typography>
                    </Stack>
                  </Stack>
                  {unlockAction}
                </>
              )}
              {unlocking && (
                <>
                  <Typography variant="h5" color="text.secondary" sx={{ mb: 1.5 }}>
                    Preparing HD image
                  </Typography>
                  <Button variant="contained" color="secondary" disabled
                    startIcon={<CircularProgress size={16} color="inherit" />}>
                    Generating HD Image…
                  </Button>
                </>
              )}
              {currentImage?.unlocked && !unlocking && (
                <>
                  <Typography variant="h5" color="text.secondary" sx={{ mb: 1.5 }}>
                    HD Image Unlocked!
                  </Typography>
                  <UnlockButton image={currentImage} isAdmin={isAdmin} />
                </>
              )}
            </Card>
          )}

          {hasScore && (
            <Box sx={{ mb: 2 }}>
              <Typography variant="h5" align={isMobile ? "center" : "left"} sx={{ mb: 1 }}>
                Scannability
              </Typography>
              <Box sx={{ display: "flex", justifyContent: isMobile ? "center" : "flex-start" }}>
                <Box>
                  <Stack direction="row" spacing={0.5} sx={{ mb: 0.5 }}>
                    {Array.from({ length: 5 }, (_, i) => (
                      <Box key={i} sx={{ width: 36, height: 22, borderRadius: 1,
                        bgcolor: i < filledSegments ? scannability.color : "#CCCCCC" }} />
                    ))}
                  </Stack>
                  <Typography variant="caption" sx={{ color: scannability.color, fontWeight: 700, display: "block" }}>
                    {scannability.label}
                  </Typography>
                </Box>
              </Box>
            </Box>
          )}

          <Typography variant="h5" align={isMobile ? "center" : "left"}>
            Image Details
          </Typography>
          <List>
            <ListItemText primary="Date created"
              secondary={dayjs(currentImage?.created_at).format("MMMM D, YYYY")}
              align={isMobile ? "center" : "left"} />
            <ListItemText primary="QR Content" secondary={currentImage?.content}
              align={isMobile ? "center" : "left"} />
            <ListItemText primary="Prompt" secondary={currentImage?.prompt}
              align={isMobile ? "center" : "left"} />
            <ListItemText primary="Style" secondary={currentImage?.style_title}
              align={isMobile ? "center" : "left"} />
            <ListItemText primary="Seed" secondary={currentImage?.seed}
              align={isMobile ? "center" : "left"} />
            <ListItemText primary="Image Dimensions"
              secondary={`${currentImage?.width} x ${currentImage?.height} px`}
              align={isMobile ? "center" : "left"} />
            <ListItemText primary="QR Code Weight" secondary={currentImage?.qr_weight}
              align={isMobile ? "center" : "left"} />
            <ListItemText primary="Image Id" secondary={currentImage?._id}
              align={isMobile ? "center" : "left"} />
          </List>
        </div>
      </Box>
    );
  }

  /* -------------------------------------------------------------------------- */
  /*  STANDALONE PAGE MODE (showActions=false) — new design                      */
  /* -------------------------------------------------------------------------- */
  return (
    <Box sx={{ width: "100%", display: "flex", flexDirection: "column" }}>
      {!iterateOpen && !iterateActive && (
        <>
          {currentImage?.content && (
            <Box>
              <Typography variant="overline" sx={{ display: "block", mb: 1 }}>
                Links to
              </Typography>
              <Box
                component="a"
                href={
                  currentImage.content.startsWith("http")
                    ? currentImage.content
                    : `https://${currentImage.content}`
                }
                target="_blank"
                rel="noopener noreferrer"
                sx={{
                  display: "inline-flex",
                  alignItems: "center",
                  gap: 1.125,
                  textDecoration: "none",
                  color: "primary.main",
                  maxWidth: "100%",
                }}
              >
                <LinkIcon sx={{ flexShrink: 0, fontSize: 20 }} />
                <Typography
                  variant="h3"
                  sx={{
                    fontFamily: "Georgia, 'Times New Roman', serif",
                    fontStyle: "italic",
                    fontSize: "23px",
                    color: "primary.main",
                    whiteSpace: "nowrap",
                    overflow: "hidden",
                    textOverflow: "ellipsis",
                    lineHeight: 1.2,
                  }}
                >
                  {currentImage.content}
                </Typography>
              </Box>
            </Box>
          )}

          {/* STYLE + SCANNABILITY */}
          <Box
            sx={{
              display: "flex",
              gap: 4,
              alignItems: "flex-start",
              mt: 3.25,
              pt: 3,
              borderTop: "1px solid",
              borderTopColor: "divider",
            }}
          >
            {currentImage?.style_title && (
              <Box sx={{ flex: 1, minWidth: 0 }}>
                <Typography variant="overline" sx={{ display: "block", mb: 1.25 }}>
                  Style
                </Typography>
                <Chip
                  label={currentImage.style_title.toUpperCase()}
                  size="small"
                  sx={{
                    bgcolor: "background.elevated",
                    color: "primary.light",
                    fontWeight: 700,
                    fontSize: "12px",
                    letterSpacing: "0.08em",
                    height: "36px",
                    borderRadius: "999px",
                  }}
                />
              </Box>
            )}

            {hasScore && (
              <Box sx={{ flex: 1, minWidth: 0 }}>
                <Typography variant="overline" sx={{ display: "block", mb: 1.25 }}>
                  Scannability
                </Typography>
                <ScannabilityRing score={score} diameter={40} />
              </Box>
            )}
          </Box>

          {hasScore && score < 80 && (
            <Box sx={{ mt: 2, display: "flex", alignItems: "flex-start", gap: 0.75 }}>
              <InfoOutlinedIcon sx={{ color: "#FF8585", fontSize: 18, mt: "1px", flexShrink: 0 }} />
              <Typography variant="body2" sx={{ color: "#FF8585" }}>
                Scannability might be low.{" "}
                <Box
                  component="span"
                  onClick={() => setIterateOpen(true)}
                  sx={{
                    color: "#FF8585",
                    fontWeight: 700,
                    cursor: "pointer",
                    textDecoration: "underline",
                  }}
                >
                  Increase QR Weight
                </Box>{" "}
                to improve it.
              </Typography>
            </Box>
          )}

          {/* PROMPT */}
          {currentImage?.prompt && (
            <Box sx={{ mt: 3.25, pt: 3, borderTop: "1px solid", borderTopColor: "divider" }}>
              <Typography variant="overline" sx={{ display: "block", mb: 1.25 }}>
                Prompt
              </Typography>
              <Box
                sx={{
                  bgcolor: "background.well",
                  border: "1px solid",
                  borderColor: "divider",
                  borderRadius: "12px",
                  p: "16px 18px",
                  pr: "52px",
                  color: "text.secondary",
                  fontSize: "14px",
                  lineHeight: 1.55,
                  position: "relative",
                }}
              >
                {currentImage.prompt}
                <IconButton
                  size="small"
                  onClick={handleCopyPrompt}
                  sx={{
                    position: "absolute",
                    top: 10,
                    right: 10,
                    width: 30,
                    height: 30,
                    borderRadius: "8px",
                    bgcolor: "background.elevated",
                    color: promptCopied ? "primary.main" : "text.secondary",
                    "&:hover": { bgcolor: "#3a3a3a" },
                  }}
                >
                  <ContentCopyIcon sx={{ fontSize: 15 }} />
                </IconButton>
              </Box>
            </Box>
          )}

          {/* UNLOCK CARD */}
          {showUnlockCard && (
            <Box sx={{ mt: 4, bgcolor: "primary.light", borderRadius: "16px", p: 3 }}>
              {!currentImage?.unlocked && !unlocking && (
                <>
                  <Typography variant="h3" sx={{ fontSize: "24px", color: "background.default", lineHeight: 1.12, mb: 0.75 }}>
                    Unlock the full-resolution QR code
                  </Typography>
                  <Typography sx={{ fontSize: "14px", color: "#2f7d4f", lineHeight: 1.45 }}>
                    Watermark removed · print-ready PNG · scans on every reader.
                  </Typography>
                  <Box sx={{ mt: 2.25 }}>
                    {unlockAction}
                  </Box>
                </>
              )}
              {unlocking && (
                <>
                  <Typography variant="h3" sx={{ fontSize: "24px", color: "background.default", lineHeight: 1.12, mb: 0.75 }}>
                    Preparing HD image
                  </Typography>
                  <Button
                    variant="contained"
                    color="primary"
                    disabled
                    fullWidth
                    startIcon={<CircularProgress size={16} color="inherit" />}
                    sx={{ mt: 1 }}
                  >
                    Generating HD Image…
                  </Button>
                </>
              )}
              {currentImage?.unlocked && !unlocking && (
                <>
                  <Typography variant="h3" sx={{ fontSize: "24px", color: "background.default", lineHeight: 1.12, mb: 0.75 }}>
                    HD Image Unlocked!
                  </Typography>
                  <Box sx={{ mt: 2.25 }}>
                    <UnlockButton image={currentImage} isAdmin={isAdmin} />
                  </Box>
                </>
              )}
            </Box>
          )}
        </>
      )}

      {/* ITERATE PANEL */}
      <Box sx={{ mt: iterateOpen || iterateActive ? 0 : 4 }}>
        <IteratePanel
          image={currentImage}
          isOpen={iterateOpen}
          onOpen={() => setIterateOpen(true)}
          onClose={() => setIterateOpen(false)}
          onGeneratingChange={(active) => setIterateActive(active)}
          isOwner={isOwner}
        />
      </Box>
    </Box>
  );
}
