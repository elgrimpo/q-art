"use client";
import React, { useEffect, useRef, useState } from "react";
import { Box, Button } from "@mui/material";
import { useRouter } from "next/navigation";
import { useSession } from "next-auth/react";

import "../../globals.css";
import promptRandomizer from "@/_utils/PromptGenerator";
import { useStore } from "@/store";
import SimpleDialog from "@/_components/SimpleDialog";
import SavingGenerationPreview from "@/_components/SavingGenerationPreview";
import GenerationFormFields from "./(formComponents)/GenerationFormFields";
import GeneratingLoader from "./(formComponents)/GeneratingLoader";
import { retryGenerationSave, startGeneration } from "@/_utils/ImagesUtils";
import { useGenerationPolling } from "@/_utils/useGenerationPolling";
import { creatorGenerationContext, trackCreatorEvent } from "@/_utils/creatorAnalytics";
import { rememberPreviewJob } from "@/_utils/previewMetrics";
import { selectRandomStyle, RANDOM_STYLE_ID, generationStyles as styles } from "@/_utils/ImageStyles";

function nextGenerationNumber() {
  if (typeof window === "undefined") return 1;
  try {
    const prev = parseInt(
      window.sessionStorage.getItem("qrai_generation_count") || "0",
      10,
    );
    const next = Number.isNaN(prev) ? 1 : prev + 1;
    window.sessionStorage.setItem("qrai_generation_count", String(next));
    return next;
  } catch {
    return 1;
  }
}

function GenerateForm() {
  const {
    user,
    generateFormValues,
    setGenerateFormValues,
    openAlert,
    generatingImage,
    setGeneratingImage,
  } = useStore();

  const router = useRouter();
  const { data: session, update: updateSession } = useSession();

  const [dialogContent, setDialogContent] = useState({});
  const [dialogOpen, setDialogOpen] = useState(false);
  const [submitDisabled, setSubmitDisabled] = useState(true);
  const [jobId, setJobId] = useState(null);
  const [preview, setPreview] = useState(null);
  const [saveError, setSaveError] = useState(false);
  const [pollRevision, setPollRevision] = useState(0);
  const savingPreview = (generatingImage || saveError) && preview?.jobId === jobId ? preview : null;

  // Measure the form box's natural height while it's showing the fields, so
  // switching into the loading state can lock to that height instead of
  // resizing to fit the loader's own dimensions.
  const paperBoxRef = useRef(null);
  const [formHeight, setFormHeight] = useState(null);

  useEffect(() => {
    if (generatingImage) return;
    const el = paperBoxRef.current;
    if (!el) return;
    const measure = () => setFormHeight(el.getBoundingClientRect().height);
    measure();
    const observer = new ResizeObserver(measure);
    observer.observe(el);
    return () => observer.disconnect();
  }, [generatingImage]);

  // Deep-link support for the /styles/[slug] landing pages: "Generate with
  // this style" (?style=watercolor-qr-code) preselects the matching style;
  // a prompt-idea chip (?style=...&prompt=...) also prefills the prompt
  // field without submitting. Style page slugs are keyword-rich
  // ("watercolor-qr-code"); strip that suffix back off to match ImageStyles
  // by title alone.
  useEffect(() => {
    if (typeof window === "undefined") return;
    const params = new URLSearchParams(window.location.search);
    const styleParam = params.get("style");
    const promptParam = params.get("prompt");
    if (!styleParam && !promptParam) return;

    const match = styleParam
      ? styles.find(
          (s) =>
            s.id !== RANDOM_STYLE_ID &&
            s.title.toLowerCase().replace(/\s+/g, "-") ===
              styleParam.toLowerCase().replace(/-qr-code$/, ""),
        )
      : null;

    setGenerateFormValues((prev) => ({
      ...prev,
      ...(match && { style_id: match.id, style_title: match.title }),
      ...(promptParam && { prompt: promptParam }),
    }));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const handleInputChange = (e) => {
    const { name, value } = e.target;
    setGenerateFormValues({ ...generateFormValues, [name]: value });
  };

  useEffect(() => {
    if (generateFormValues.website && generateFormValues.prompt) {
      setSubmitDisabled(false);
    } else {
      setSubmitDisabled(true);
    }

    if (generateFormValues.prompt === "") {
      setGenerateFormValues((prev) =>
        prev.prompt === "" ? { ...prev, prompt: promptRandomizer() } : prev,
      );
    }
  }, [generateFormValues]);

  const handleStyleChipClick = (item) => {
    setGenerateFormValues({
      ...generateFormValues,
      style_id: item.id,
      style_title: item.title,
    });
  };

  const handleDialogClose = () => setDialogOpen(false);

  const handleInsufficientCredits = () => {
    setDialogContent({
      title: "Sign in to keep going",
      description: "Sign in to keep generating and save your images to your profile.",
      primaryActionText: "Sign In",
      primaryAction: () => router.push("/api/auth/signin"),
      secondaryActionText: "Close",
      secondaryAction: handleDialogClose,
    });
    setDialogOpen(true);
  };

  const updateGuestCredits = async (newCredits) => {
    try {
      const result = await updateSession({
        ...session,
        user: { ...session.user, credits: newCredits },
      });
      useStore.setState({ user: { ...user, credits: newCredits } });
      if (result?.user?.credits === newCredits) return true;
      console.error("updateGuestCredits: Credits update verification failed");
      return false;
    } catch (error) {
      console.error("updateGuestCredits: Error updating credits:", error);
      return false;
    }
  };

  const percent = useGenerationPolling(jobId, {
    onPreview: setPreview,
    pollRevision,
    onSucceeded: (image) => {
      setGeneratingImage(false);
      setSaveError(false);
      openAlert("success", "Image generated successfully!");
      if (user?.is_guest && Number.isFinite(user.credits)) {
        void updateGuestCredits(Math.max(0, user.credits - 1));
      }
      router.push("/images/" + image._id + "?justGenerated=true");
    },
    onFailed: (error) => {
      if (error.recoveryAction === "retry_save") {
        setGeneratingImage(false);
        setSaveError(true);
        return;
      }
      console.error("handleGenerate: Generation error:", error);
      if (error.message === "InsufficientCredits") {
        handleInsufficientCredits();
      } else {
        openAlert("error", "Failed to generate image. Please try again.");
      }
      setGeneratingImage(false);
    },
  });

  const submitting = useRef(false);
  const handleRetrySave = async () => {
    if (submitting.current) return;
    submitting.current = true;
    try {
      await retryGenerationSave(jobId);
      setSaveError(false);
      setGeneratingImage(true);
      setPollRevision((value) => value + 1);
    } catch (error) {
      if (error.message === "SaveExpired") setSaveError(false);
      openAlert("error", error.message === "SaveExpired"
        ? "The saved preview expired. Generate a new image to try again."
        : "Couldn’t restart saving. Please try again.");
    } finally {
      submitting.current = false;
    }
  };
  const handleGenerate = async () => {
    if (submitting.current || generatingImage) return;
    submitting.current = true;
    setPreview(null);
    setSaveError(false);
    setGeneratingImage(true);
    const startedAt = performance.now();
    const requestId = crypto.randomUUID();
    const analytics = creatorGenerationContext("generate");
    try {
      const generationNumber = nextGenerationNumber();
      trackCreatorEvent("Generate Image", {
        entry_page: analytics.entry_page,
        userId: user?.id,
        request_id: requestId,
        style_title: generateFormValues.style_title,
        qr_weight: generateFormValues.qr_weight,
        isGuest: user?.is_guest || false,
        generation_number: generationNumber,
        is_first_generation: generationNumber === 1,
      });

      let generateForm = generateFormValues;
      if (generateForm.style_id === RANDOM_STYLE_ID) {
        const randomStyle = selectRandomStyle();
        generateForm = {
          ...generateFormValues,
          style_id: randomStyle.id,
          style_title: randomStyle.title,
        };
      }

      const { job_id } = await startGeneration(generateForm, user, requestId, analytics);
      rememberPreviewJob(job_id, {
        startedAt, requestId, styleId: generateForm.style_id, entryPoint: "generate",
        entryPage: analytics.entry_page,
      });
      setJobId(job_id);
    } catch (error) {
      trackCreatorEvent("QR Generation Submission Unconfirmed", {
        request_id: requestId, entry_page: analytics.entry_page, entry_point: analytics.entry_point,
      });
      console.error("Generation submission could not be confirmed:", error);
      if (error.message === "InsufficientCredits") {
        handleInsufficientCredits();
      } else {
        openAlert("error", "Failed to generate image. Please try again.");
      }
      setGeneratingImage(false);
    } finally {
      submitting.current = false;
    }
  };

  return (
    <Box sx={{ mt: 4, width: "100%", maxWidth: "720px" }}>
      <Box
        ref={paperBoxRef}
        sx={{
          backgroundColor: "background.paper",
          border: "1px solid",
          borderColor: "divider",
          borderRadius: "16px",
          width: "100%",
          boxSizing: "border-box",
          padding: generatingImage && !savingPreview && formHeight ? 0 : { xs: 2, sm: 3 },
          ...(generatingImage && !savingPreview && formHeight ? { height: `${formHeight}px` } : {}),
        }}
      >
        {savingPreview && <SavingGenerationPreview key={jobId} {...savingPreview}
          retrySave={saveError ? handleRetrySave : undefined} />}
        {saveError && !savingPreview && <Button onClick={handleRetrySave}>Retry Save</Button>}
        {generatingImage && !savingPreview ? (
          <GeneratingLoader fill={Boolean(formHeight)} percent={percent} />
        ) : (
          <Box sx={{ width: "100%" }}>
            <GenerationFormFields
              values={generateFormValues}
              onFieldChange={handleInputChange}
              onStyleChange={handleStyleChipClick}
              onQrWeightChange={(val) =>
                setGenerateFormValues({ ...generateFormValues, qr_weight: val })
              }
              showQrWeight={false}
              urlDisabled={false}
            />

            <Button
              variant="contained"
              color="primary"
              size="large"
              fullWidth
              aria-label="generate"
              disabled={submitDisabled || generatingImage}
              onClick={() => handleGenerate()}
              sx={{
    "&:not(.Mui-disabled)": {
      background: "linear-gradient(90.29deg, #8DDF9C 39%, #73DBCC 99.75%)",
      boxShadow: "none",
    },
   mt: 3
  }}
            >
              Generate
            </Button>
          </Box>
        )}
      </Box>

      <SimpleDialog
        open={dialogOpen}
        onClose={handleDialogClose}
        title={dialogContent.title}
        description={dialogContent.description}
        primaryActionText={dialogContent.primaryActionText}
        primaryAction={dialogContent.primaryAction}
        secondaryActionText={dialogContent.secondaryActionText}
        secondaryAction={dialogContent.secondaryAction}
      />
    </Box>
  );
}

export default GenerateForm;
