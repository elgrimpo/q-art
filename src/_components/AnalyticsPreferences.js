"use client";
import { Button } from "@mui/material";
import useAmplitudeContext from "../_context/useAmplitudeContext";

export default function AnalyticsPreferences() {
  const { openAnalyticsPreferences } = useAmplitudeContext();
  return <Button onClick={openAnalyticsPreferences}>Analytics preferences</Button>;
}
