"use client";

//Libraries imports
import React, { useState, useEffect } from "react";
import { Chip } from "@mui/material";
import FavoriteTwoToneIcon from "@mui/icons-material/FavoriteTwoTone";
import FavoriteIcon from "@mui/icons-material/Favorite";
import * as amplitude from "@amplitude/analytics-browser";

// App imports
import { useStore } from "@/store";
import { likeImage } from "@/_utils/ImagesUtils";
import theme from "@/_styles/theme.js";

/* -------------------------------------------------------------------------- */
/*                               COMPONENT START                              */
/* -------------------------------------------------------------------------- */
export default function LikeButton(props) {
  const { image, user, customLikeAction } = props;
  const { openAlert } = useStore();

  const [count, setCount] = useState(image?.likes_count ?? 0);
  const [isLiked, setIsLiked] = useState(!!image?.liked_by_me);

  useEffect(() => {
    setCount(image?.likes_count ?? 0);
    setIsLiked(!!image?.liked_by_me);
  }, [image]);

  const handleLike = async () => {
    if (!user?._id || user.is_guest) return;
    try {
      await likeImage(image._id);
      amplitude.track(isLiked ? "Unlike image" : "Like image");
      const nextCount = Math.max(0, count + (isLiked ? -1 : 1));
      setIsLiked(!isLiked);
      setCount(nextCount);
      customLikeAction?.(image._id, { likes_count: nextCount, liked_by_me: !isLiked });
    } catch {
      openAlert("error", "There was a problem with liking the image");
    }
  };

  return (
    <Chip
      color="secondary"
      variant="contained"
      icon={
        isLiked ? (
          <FavoriteIcon sx={{ fill: "#FF8585" }} />
        ) : (
          <FavoriteTwoToneIcon color="primary" />
        )
      }
      label={count}
      sx={{
        height: "40px",
        borderRadius: "24px",
        color: isLiked ? "#FF8585" : theme.palette.primary.main,
      }}
      onClick={() => handleLike()}
      key={image?._id}
    />
  );
}
