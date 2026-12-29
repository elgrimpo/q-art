import pytest
from io import BytesIO
from unittest.mock import patch
from PIL import Image

import base64
import qrcode as qrcode_lib

from api.utils.utils import (
    parse_seed,
    prepare_img2img_request,
    fit_qr_to_canvas,
    createImagesFilterQuery,
    create_watermark,
    badge_geometry,
    REFERENCE_MODULES,
    SHORT_PROMPT_THRESHOLD,
    QUALITY_SUFFIX,
)


def _real_qr_base64() -> str:
    """A genuine QR PNG (base64) so tests exercise the fit_qr_to_canvas path
    rather than the non-image fallback."""
    qr = qrcode_lib.QRCode(
        error_correction=qrcode_lib.constants.ERROR_CORRECT_H, border=12
    )
    qr.add_data("https://example.com")
    img = qr.make_image(fill_color="black", back_color="white").convert("RGB")
    buf = BytesIO()
    img.save(buf, format="PNG")
    return base64.b64encode(buf.getvalue()).decode("ascii")


# ---------------------------------------------------------------------------- #
#                          FIT QR TO OUTPUT CANVAS                             #
# ---------------------------------------------------------------------------- #

class TestFitQrToCanvas:
    def _decode(self, b64):
        return Image.open(BytesIO(base64.b64decode(b64))).convert("RGB")

    def test_control_image_matches_output_dimensions(self):
        out = fit_qr_to_canvas(_real_qr_base64(), 768, 1152)
        assert self._decode(out).size == (768, 1152)

    def test_qr_stays_square_and_fills_shorter_side(self):
        # The QR occupies a centered 768x768 square; rows above/below it are the
        # white padding, so pixels at the vertical extremes are pure white.
        img = self._decode(fit_qr_to_canvas(_real_qr_base64(), 768, 1152))
        assert img.getpixel((384, 2)) == (255, 255, 255)
        assert img.getpixel((384, 1149)) == (255, 255, 255)

    def test_non_image_input_returned_unchanged(self):
        assert fit_qr_to_canvas("base64string==", 768, 1152) == "base64string=="


# ---------------------------------------------------------------------------- #
#                                PARSE SEED                                    #
# ---------------------------------------------------------------------------- #

class TestParseSeed:
    def test_extracts_seed_value(self):
        metadata = "Steps: 30, Sampler: DPM++ 2M Karras, Seed: 12345, Size: 512x512"
        assert parse_seed(metadata) == 12345

    def test_returns_none_when_missing(self):
        assert parse_seed("Steps: 30, Sampler: DPM++ 2M Karras") is None

    def test_returns_int(self):
        assert isinstance(parse_seed("Seed: 99"), int)

    def test_large_seed_value(self):
        assert parse_seed("Seed: 3141592653") == 3141592653


# ---------------------------------------------------------------------------- #
#                         PREPARE IMG2IMG REQUEST                              #
# ---------------------------------------------------------------------------- #

class TestPrepareImg2ImgRequest:
    BASE = dict(
        prompt="a dragon",
        negative_prompt="ugly",
        sd_model="sd-v1-5",
        seed=42,
        image_base64_str="base64string==",
        style_prompt=", cinematic",
    )

    def _req(self, qr_weight=0, style_modifier=0):
        return prepare_img2img_request(**self.BASE, qr_weight=qr_weight, style_modifier=style_modifier)

    def test_qrcode_monster_strength_default(self):
        unit = self._req()["controlnet_units"][1]
        assert unit["strength"] == round(1.40 + 0 * 0.05, 2)

    def test_qrcode_monster_guidance_start_default(self):
        unit = self._req()["controlnet_units"][1]
        assert unit["guidance_start"] == round(0.4 - 0 * 0.025, 2)

    def test_qrcode_monster_strength_scales_with_qr_weight(self):
        unit = self._req(qr_weight=2)["controlnet_units"][1]
        assert unit["strength"] == round(1.40 + 2 * 0.05, 2)

    def test_qrcode_monster_guidance_start_scales_with_qr_weight(self):
        unit = self._req(qr_weight=2)["controlnet_units"][1]
        assert unit["guidance_start"] == round(0.4 - 2 * 0.025, 2)

    def test_qrcode_monster_guidance_end_scales_with_qr_weight(self):
        unit = self._req(qr_weight=2)["controlnet_units"][1]
        assert unit["guidance_end"] == round(0.925 + 2 * 0.0125, 2)

    def test_style_modifier_combines_additively_with_qr_weight(self):
        # qr_weight=1 + style_modifier=1 must produce the same request as qr_weight=2 alone.
        combined = self._req(qr_weight=1, style_modifier=1)["controlnet_units"][1]
        solo = self._req(qr_weight=2, style_modifier=0)["controlnet_units"][1]
        assert combined["strength"] == solo["strength"]
        assert combined["guidance_start"] == solo["guidance_start"]
        assert combined["guidance_end"] == solo["guidance_end"]

    def test_top_level_strength_scales_with_combined_weight(self):
        req = self._req(qr_weight=2, style_modifier=-1)
        assert req["strength"] == round(0.925 + 1 * 0.0125, 2)

    def test_always_two_controlnet_units(self):
        assert len(self._req()["controlnet_units"]) == 2

    def test_first_unit_is_brightness(self):
        assert self._req()["controlnet_units"][0]["model_name"] == "control_v1p_sd15_brightness"

    def test_second_unit_is_qrcode_monster(self):
        assert self._req()["controlnet_units"][1]["model_name"] == "control_v1p_sd15_qrcode_monster_v2"

    def test_prompt_is_concatenated(self):
        # Use a long prompt (>= 7 words) so suffix is NOT appended
        long_prompt = "a beautiful dragon soaring over misty mountain peaks"
        base = dict(self.BASE)
        base["prompt"] = long_prompt
        req = prepare_img2img_request(**base, qr_weight=0)
        assert req["prompt"] == long_prompt + self.BASE["style_prompt"]

    def test_brightness_unit_strength_default(self):
        # qr_weight=0, style_modifier=0 (defaults) → strength 0.4
        assert self._req()["controlnet_units"][0]["strength"] == round(0.4 + 0 * 0.025, 2)

    def test_brightness_unit_strength_formula(self):
        assert self._req(qr_weight=-2)["controlnet_units"][0]["strength"] == round(0.4 + -2 * 0.025, 2)
        assert self._req(qr_weight=-1)["controlnet_units"][0]["strength"] == round(0.4 + -1 * 0.025, 2)
        assert self._req(qr_weight=1)["controlnet_units"][0]["strength"] == round(0.4 + 1 * 0.025, 2)
        assert self._req(qr_weight=2)["controlnet_units"][0]["strength"] == round(0.4 + 2 * 0.025, 2)

    def test_brightness_unit_strength_includes_style_modifier(self):
        assert self._req(qr_weight=1, style_modifier=1)["controlnet_units"][0]["strength"] == round(0.4 + 2 * 0.025, 2)

    def test_loras_default_to_empty_list(self):
        assert self._req()["loras"] == []

    def test_loras_passed_through(self):
        from api.schemas.schemas import StyleLora
        loras = [StyleLora(model_name="Paper_quilling_88102", strength="0.7")]
        req = prepare_img2img_request(**self.BASE, qr_weight=0, loras=loras)
        # Normalized to plain dicts with float strength (styles sometimes
        # store strength as a string).
        assert req["loras"] == [{"model_name": "Paper_quilling_88102", "strength": 0.7}]


# ---------------------------------------------------------------------------- #
#                        SHORT PROMPT QUALITY SUFFIX                           #
# ---------------------------------------------------------------------------- #

class TestShortPromptSuffix:
    BASE = dict(
        negative_prompt="ugly",
        sd_model="sd-v1-5",
        seed=42,
        image_base64_str="base64string==",
        style_prompt="",
        qr_weight=0,
    )

    def test_short_prompt_gets_suffix(self):
        req = prepare_img2img_request(prompt="a cat", **self.BASE)
        assert QUALITY_SUFFIX in req["prompt"]

    def test_long_prompt_unchanged(self):
        long_prompt = "a beautiful dragon soaring over misty mountain peaks at golden hour"
        req = prepare_img2img_request(prompt=long_prompt, **self.BASE)
        assert req["prompt"] == long_prompt + self.BASE["style_prompt"]

    def test_prompt_at_threshold_unchanged(self):
        # A prompt with exactly SHORT_PROMPT_THRESHOLD words must NOT get the suffix
        prompt = " ".join(["word"] * SHORT_PROMPT_THRESHOLD)
        req = prepare_img2img_request(prompt=prompt, **self.BASE)
        assert QUALITY_SUFFIX not in req["prompt"]

    def test_suffix_combined_with_style_prompt(self):
        req = prepare_img2img_request(prompt="a cat", style_prompt=", cinematic", **{
            k: v for k, v in self.BASE.items() if k != "style_prompt"
        })
        assert QUALITY_SUFFIX in req["prompt"]
        assert ", cinematic" in req["prompt"]

    def test_threshold_is_int(self):
        assert isinstance(SHORT_PROMPT_THRESHOLD, int)

    def test_suffix_is_string(self):
        assert isinstance(QUALITY_SUFFIX, str)
        assert len(QUALITY_SUFFIX) > 0


# ---------------------------------------------------------------------------- #
#                                PREPARE DOC                                    #
# ---------------------------------------------------------------------------- #

from api.utils.utils import prepare_doc


class TestPrepareDoc:
    def _req(self):
        return prepare_img2img_request(
            prompt="a dragon",
            negative_prompt="ugly",
            sd_model="sd-v1-5",
            seed=42,
            image_base64_str="base64string==",
            qr_weight=0,
            style_prompt=", cinematic",
        )

    def test_style_id_is_stored_on_the_doc(self):
        doc = prepare_doc(
            self._req(), 42, "https://example.com", 0, "user_1", "a dragon",
            ", cinematic", "Cinematic", style_id="507f1f77bcf86cd799439099",
        )
        assert doc.style_id == "507f1f77bcf86cd799439099"

    def test_style_id_defaults_to_none(self):
        doc = prepare_doc(
            self._req(), 42, "https://example.com", 0, "user_1", "a dragon",
            ", cinematic", "Cinematic",
        )
        assert doc.style_id is None


# ---------------------------------------------------------------------------- #
#                         CREATE IMAGES FILTER QUERY                           #
# ---------------------------------------------------------------------------- #

class TestCreateImagesFilterQuery:
    def test_no_args_returns_empty_query(self):
        assert createImagesFilterQuery() == {}

    def test_user_id_included(self):
        query = createImagesFilterQuery(user_id="user123")
        assert query["user_id"] == "user123"

    def test_exclude_user_id(self):
        query = createImagesFilterQuery(exclude_user_id="user123")
        assert query["user_id"] == {"$ne": "user123"}

    def test_image_style_filter(self):
        query = createImagesFilterQuery(image_style="Cyberpunk")
        assert query["style_title"] == "Cyberpunk"

    def test_time_period_today_adds_created_at(self):
        query = createImagesFilterQuery(time_period="Today")
        assert "created_at" in query
        assert "$gte" in query["created_at"] and "$lte" in query["created_at"]

    def test_time_period_this_week(self):
        assert "created_at" in createImagesFilterQuery(time_period="This Week")

    def test_time_period_this_month(self):
        assert "created_at" in createImagesFilterQuery(time_period="This Month")

    def test_time_period_this_year(self):
        assert "created_at" in createImagesFilterQuery(time_period="This Year")

    def test_liked_by_me_adds_nested_query(self):
        query = createImagesFilterQuery(likes="Liked by me", user_id="user123")
        assert query["likes.userId"] == "user123"

    def test_multiple_filters_combined(self):
        query = createImagesFilterQuery(
            user_id="user123", image_style="Anime", time_period="Today"
        )
        assert query["user_id"] == "user123"
        assert query["style_title"] == "Anime"
        assert "created_at" in query

    def test_filter_query_featured_true(self):
        query = createImagesFilterQuery(None, None, None, None, None, featured=True)
        assert query["featured"] is True

    def test_filter_query_featured_none_omits_key(self):
        query = createImagesFilterQuery(None, None, None, None, None, featured=None)
        assert "featured" not in query


# ---------------------------------------------------------------------------- #
#                             CREATE WATERMARK                                 #
# ---------------------------------------------------------------------------- #

class TestBadgeGeometry:
    def test_position_matches_the_literal_qr_finder_square(self):
        # Verified against a real generation (see commit history): the
        # unnudged literal position lines up with the AI-rendered structure
        # almost exactly, so this must be the literal point — not an
        # empirically nudged one.
        center, _ = badge_geometry(768, 1152, REFERENCE_MODULES)
        assert tuple(round(c) for c in center) == (640, 320)

    def test_badge_size_matches_the_real_finder_square_size(self):
        # Regression test: the badge must be sized to literally equal the
        # QR's real finder-square size, not scaled relative to its own
        # native 151x152 asset dimensions. Scaling relative to the native
        # asset was the actual bug — it made the badge ~26% too big at
        # every URL length, since the native asset doesn't happen to match
        # the finder square's real pixel size at any reference point.
        for modules_count, expected_size in [(21, 185.4), (37, 119.5), (57, 82.7)]:
            _, finder_size = badge_geometry(768, 1152, modules_count)
            assert finder_size == pytest.approx(expected_size, abs=0.1)

    def test_shorter_url_produces_larger_finder_size(self):
        _, size_short = badge_geometry(768, 1152, 25)
        _, size_reference = badge_geometry(768, 1152, REFERENCE_MODULES)
        assert size_short > size_reference

    def test_longer_url_produces_smaller_finder_size(self):
        _, size_long = badge_geometry(768, 1152, 57)
        _, size_reference = badge_geometry(768, 1152, REFERENCE_MODULES)
        assert size_long < size_reference

    def test_center_shifts_with_modules_count(self):
        # Regression test for "size/position doesn't adjust for different
        # URL lengths" — modules_count must actually change the output, not
        # be silently ignored.
        center_short, _ = badge_geometry(768, 1152, 25)
        center_long, _ = badge_geometry(768, 1152, 57)
        assert center_short != center_long

    def test_square_canvas_still_letterboxes_correctly(self):
        # The canvas-aspect-ratio fix (badge tracks the QR's own square
        # footprint, not the full canvas) must still hold once modules_count
        # is part of the formula.
        center, finder_size = badge_geometry(768, 768, REFERENCE_MODULES)
        assert tuple(round(c) for c in center) == (640, 128)
        assert finder_size == pytest.approx(119.5, abs=0.1)


class TestCreateWatermark:
    def _img(self, size=(512, 512)):
        return Image.new("RGB", size, "white")

    def test_returns_pil_image(self):
        result = create_watermark(self._img(), REFERENCE_MODULES)
        assert isinstance(result, Image.Image)

    def test_preserves_original_dimensions(self):
        img = self._img((512, 512))
        result = create_watermark(img, REFERENCE_MODULES)
        assert result.size == img.size

    def test_does_not_mutate_original(self):
        img = self._img()
        original_pixel = img.getpixel((0, 0))
        create_watermark(img, REFERENCE_MODULES)
        assert img.getpixel((0, 0)) == original_pixel

    def test_returns_none_when_watermark_file_missing(self):
        with patch("api.utils.utils.Image.open", side_effect=FileNotFoundError):
            result = create_watermark(self._img(), REFERENCE_MODULES)
        assert result is None

    def test_places_badge_near_qr_top_right_finder_square_on_portrait_canvas(self):
        img = self._img((768, 1152))
        result = create_watermark(img, REFERENCE_MODULES)
        # A white pixel at badge_geometry()'s center means the badge didn't
        # land where expected. Computing via badge_geometry() (rather than a
        # hardcoded literal) keeps this test in sync as the position gets
        # tuned, and exercises the real letterboxing math for a non-square
        # canvas.
        center, _ = badge_geometry(768, 1152, REFERENCE_MODULES)
        assert result.getpixel(tuple(round(c) for c in center)) != (255, 255, 255)

    def test_places_badge_near_qr_top_right_finder_square_on_square_canvas(self):
        # Regression test: badge_geometry() must track the QR's own square
        # footprint, not a hardcoded absolute position tied to one specific
        # canvas shape — otherwise a plain square (non-letterboxed) canvas
        # gets the wrong position (this broke once already: the position was
        # calibrated against a 768x1152 canvas and hardcoded as absolute
        # pixels, which was wrong on the 768x768 canvas the app actually
        # ships today).
        img = self._img((768, 768))
        result = create_watermark(img, REFERENCE_MODULES)
        center, _ = badge_geometry(768, 768, REFERENCE_MODULES)
        rounded_center = tuple(round(c) for c in center)
        assert result.getpixel(rounded_center) != (255, 255, 255)
        # On a square canvas the badge must land in the TOP portion (near the
        # real finder square), not down where the portrait canvas's badge
        # would be — pin this down explicitly so a regression back to a
        # portrait-only hardcoded position fails loudly.
        assert rounded_center[1] < 768 // 2

    def test_no_longer_watermarks_bottom_right(self):
        img = self._img((768, 1152))
        result = create_watermark(img, REFERENCE_MODULES)
        # Old behavior pasted the watermark flush into the bottom-right
        # corner (the old 146x36 asset's top-left landed at roughly
        # (622, 1091)); confirm that whole region is untouched now.
        assert result.getpixel((700, 1110)) == (255, 255, 255)
        assert result.getpixel((767, 1151)) == (255, 255, 255)

    def test_badge_actually_resizes_for_a_shorter_url(self):
        # Regression test for "size doesn't adjust": a short URL (fewer
        # modules) must produce a visibly BIGGER badge than the reference
        # length, not just a repositioned same-size one. Measure the actual
        # painted width along the horizontal line through the badge's own
        # center, for both a short URL and the reference length, on the same
        # canvas — the short-URL badge's measured width must exceed the
        # reference badge's.
        def painted_width(modules_count):
            img = self._img((768, 1152))
            result = create_watermark(img, modules_count)
            center, _ = badge_geometry(768, 1152, modules_count)
            y = round(center[1])
            row = [result.getpixel((x, y)) for x in range(768)]
            painted_xs = [x for x, px in enumerate(row) if px != (255, 255, 255)]
            return max(painted_xs) - min(painted_xs)

        assert painted_width(25) > painted_width(REFERENCE_MODULES)


# ---------------------------------------------------------------------------- #
#                          STRUCTURAL SCORE                                     #
# ---------------------------------------------------------------------------- #

from api.utils.structural_score import structural_score

class TestStructuralScore:
    def test_returns_score_for_plain_image(self):
        img = Image.new("RGB", (512, 512), "white")
        result = structural_score(img, "https://example.com")
        assert isinstance(result.score, float)
        assert 0.0 <= result.score <= 100.0

    def test_plain_qr_scores_high(self):
        import qrcode as qrcode_lib
        qr = qrcode_lib.QRCode(
            error_correction=qrcode_lib.constants.ERROR_CORRECT_H, border=4
        )
        qr.add_data("https://example.com")
        img = qr.make_image(fill_color="black", back_color="white").convert("RGB")
        result = structural_score(img, "https://example.com")
        assert result.score >= 80.0, f"Expected ≥80 for clean QR, got {result.score}"


# ---------------------------------------------------------------------------- #
#                           NORMALIZE QR URL                                   #
# ---------------------------------------------------------------------------- #

from api.utils.utils import normalize_qr_url

class TestNormalizeQrUrl:
    def test_strips_https(self):
        assert normalize_qr_url("https://example.com") == "example.com"

    def test_strips_http(self):
        assert normalize_qr_url("http://example.com") == "example.com"

    def test_strips_www(self):
        assert normalize_qr_url("www.example.com") == "example.com"

    def test_strips_https_and_www(self):
        assert normalize_qr_url("https://www.example.com") == "example.com"

    def test_strips_trailing_slash(self):
        assert normalize_qr_url("https://example.com/") == "example.com"

    def test_preserves_path(self):
        assert normalize_qr_url("https://example.com/menu") == "example.com/menu"

    def test_preserves_path_with_trailing_slash(self):
        assert normalize_qr_url("https://example.com/menu/") == "example.com/menu/"

    def test_already_clean_url_unchanged(self):
        assert normalize_qr_url("example.com") == "example.com"

    def test_preserves_query_string(self):
        assert normalize_qr_url("https://example.com/page?q=1") == "example.com/page?q=1"

    def test_empty_string_unchanged(self):
        assert normalize_qr_url("") == ""
