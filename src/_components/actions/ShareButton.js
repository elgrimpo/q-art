"use client";

//Libraries imports
import React from "react";
import {
  FacebookShareButton,
  LinkedinShareButton,
  RedditShareButton,
  TwitterShareButton,
  WhatsappShareButton,
} from "react-share";
import {
  FacebookIcon,
  LinkedinIcon,
  RedditIcon,
  WhatsappIcon,
  XIcon,
} from "react-share";
import { Button, Dialog, DialogTitle, DialogContent, DialogContentText, DialogActions, Menu, MenuItem, ListItemIcon, ListItemText } from "@mui/material";
import * as amplitude from "@amplitude/analytics-browser";

// App imports
import { setImageSharing } from "@/_utils/ImagesUtils";
import { useStore } from "@/store";
import StyledIconButton from "@/_components/StyledIconButton.js";

/* -------------------------------------------------------------------------- */
/*                               COMPONENT START                              */
/* -------------------------------------------------------------------------- */
export default function ShareButton({ image, canManage, onSharingChange }) {
  const { openAlert } = useStore();
  const [shared, setShared] = React.useState(!!image?.is_shared);
  const [busy, setBusy] = React.useState(false);
  const [anchorEl, setAnchorEl] = React.useState(null);
  React.useEffect(() => setShared(!!image?.is_shared), [image?.is_shared]);
  if (!image?.watermarked_image_url || (!canManage && !shared)) return null;

  const handleClick = (event) => setAnchorEl(event.currentTarget);
  const handleClose = (social) => {
    setAnchorEl(null);
    if (typeof social === "string") amplitude.track("Share Image", { social });
  };

  const changeSharing = async (value) => {
    setBusy(true);
    try {
      const result = await setImageSharing(image._id, value);
      setShared(result.is_shared);
      onSharingChange?.(image._id, result.is_shared);
      if (!result.is_shared) {
        handleClose();
        openAlert("success", "This QR code is private again.");
      }
    } catch {
      openAlert("error", "Could not change sharing. Please try again.");
    } finally {
      setBusy(false);
    }
  };

  const shareUrl = `https://www.qr-ai.co/images/${image?._id}`;
  const shareTitle = `Check out my QR Code @qr-ai.co`;

  return (
    <div>
      <StyledIconButton
        type="share"
        variant="contained"
        color="secondary"
        tooltip={shared ? "Share QR code" : "Manage sharing"}
        handleClick={handleClick}
      />
      <Dialog open={!!anchorEl && !shared} onClose={busy ? undefined : handleClose}>
        <DialogTitle>Share this QR code publicly?</DialogTitle>
        <DialogContent>
          <DialogContentText>
            Anyone can view and scan the watermarked preview to open its destination.
            It may also appear in Explore and style examples. Your prompt and HD file stay private.
            You can stop sharing later, but others may keep copies.
          </DialogContentText>
        </DialogContent>
        <DialogActions>
          <Button onClick={handleClose} disabled={busy}>Cancel</Button>
          <Button onClick={() => changeSharing(true)} disabled={busy}>Make public</Button>
        </DialogActions>
      </Dialog>
      <Menu
        id="basic-menu"
        anchorEl={anchorEl}
        open={!!anchorEl && shared}
        onClose={handleClose}
        MenuListProps={{
          "aria-labelledby": "basic-button",
        }}
        anchorOrigin={{
          vertical: "top",
          horizontal: "left",
        }}
        transformOrigin={{
          vertical: "top",
          horizontal: "left",
        }}
      >
        <MenuItem onClick={async () => {
          try {
            await navigator.clipboard.writeText(shareUrl);
            handleClose("Copy link");
            openAlert("success", "Link copied.");
          } catch {
            openAlert("error", "Could not copy the link.");
          }
        }}>Copy public link</MenuItem>
        {canManage && (
          <MenuItem disabled={busy} onClick={() => changeSharing(false)}>Stop sharing</MenuItem>
        )}

        <MenuItem onClick={() => handleClose("Twitter")}>
          <TwitterShareButton
            url={shareUrl}
            title={shareTitle}
            className="share-button"
            style={{
              display: "flex",
              width: "100%",
            }}
          >
            <ListItemIcon>
              <XIcon size={24} round={true} />
            </ListItemIcon>
            <ListItemText align="left">X</ListItemText>
          </TwitterShareButton>
        </MenuItem>

        {/* FACEBOOK */}

        <MenuItem onClick={() => handleClose("Facebook")}>
          <FacebookShareButton
            url={shareUrl}
            hashtag="#qr_ai"
            className="share-button"
            style={{
              display: "flex",
              width: "100%",
            }}
          >
            <ListItemIcon>
              <FacebookIcon size={24} round={true} />
            </ListItemIcon>
            <ListItemText align="left">Facebook</ListItemText>
          </FacebookShareButton>
        </MenuItem>

        {/* LinkedIn */}

        <MenuItem onClick={() => handleClose("LinkedIn")}>
          <LinkedinShareButton
            url={shareUrl}
            title={shareTitle}
            source="https://www.qr-ai.co"
            className="share-button"
            style={{
              display: "flex",
              width: "100%",
            }}
          >
            <ListItemIcon>
              <LinkedinIcon size={24} round={true} />
            </ListItemIcon>
            <ListItemText align="left">LinkedIn</ListItemText>
          </LinkedinShareButton>
        </MenuItem>

        {/* Reddit */}

        <MenuItem onClick={() => handleClose("Reddit")}>
          <RedditShareButton
            url={shareUrl}
            title={shareTitle}
            className="share-button"
            style={{
              display: "flex",
              width: "100%",
            }}
          >
            <ListItemIcon>
              <RedditIcon size={24} round={true} />
            </ListItemIcon>
            <ListItemText align="left">Reddit</ListItemText>
          </RedditShareButton>
        </MenuItem>

        {/* Whatsapp */}

        <MenuItem onClick={() => handleClose("Whatsapp")}>
          <WhatsappShareButton
            url={shareUrl}
            title={shareTitle}
            className="share-button"
            style={{
              display: "flex",
              width: "100%",
            }}
          >
            <ListItemIcon>
              <WhatsappIcon size={24} round={true} />
            </ListItemIcon>
            <ListItemText align="left">Whatsapp</ListItemText>
          </WhatsappShareButton>
        </MenuItem>
      </Menu>{" "}
    </div>
  );
}
