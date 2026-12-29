"""Generate 4-to-6 image visual collages for vague-word clarification suggestions.

Uses GEMINI_IMAGE_API_KEY (separate from GEMINI_API_KEY). Falls back to a locally
rendered 2x2 visual style collage PNG when the API key has no quota or fails.
Never logs keys.
"""
import logging
import mimetypes
import os
from pathlib import Path

from django.conf import settings

logger = logging.getLogger("briefs")

_FALLBACK_MODELS = (
    "gemini-2.5-flash-image",
    "gemini-3.1-flash-lite-image",
    "gemini-3.1-flash-image",
)

_EXT_BY_MIME = {
    "image/png": ".png",
    "image/jpeg": ".jpg",
    "image/jpg": ".jpg",
    "image/webp": ".webp",
}

_STYLE_PALETTES = {
    "minimal": {
        "bg": "#F8FAFC", "card": "#FFFFFF", "ink": "#18181B",
        "muted": "#71717A", "primary": "#18181B", "soft": "#F4F4F5",
        "accent": "#E4E4E7", "badge": "MINIMAL",
    },
    "bold": {
        "bg": "#18181B", "card": "#27272A", "ink": "#FFFFFF",
        "muted": "#D4D4D8", "primary": "#EF4444", "soft": "#3F3F46",
        "accent": "#FACC15", "badge": "BOLD",
    },
    "vibrant": {
        "bg": "#0F172A", "card": "#1E293B", "ink": "#FFFFFF",
        "muted": "#CBD5E1", "primary": "#EC4899", "soft": "#334155",
        "accent": "#38BDF8", "badge": "VIBRANT",
    },
    "luxury": {
        "bg": "#1C1917", "card": "#292524", "ink": "#FAF7F2",
        "muted": "#D6D3D1", "primary": "#C28E5C", "soft": "#44403C",
        "accent": "#E7D5C0", "badge": "LUXURY",
    },
    "classic": {
        "bg": "#F5F2EB", "card": "#FFFFFF", "ink": "#1F2937",
        "muted": "#6B7280", "primary": "#7C2D12", "soft": "#EAE4D8",
        "accent": "#B45309", "badge": "CLASSIC",
    },
    "elegant": {
        "bg": "#FAF5F0", "card": "#FFFFFF", "ink": "#292524",
        "muted": "#78716C", "primary": "#92400E", "soft": "#F3ECE3",
        "accent": "#D6B89C", "badge": "ELEGANT",
    },
    "playful": {
        "bg": "#FFFBEB", "card": "#FFFFFF", "ink": "#1E1B4B",
        "muted": "#6366F1", "primary": "#F97316", "soft": "#FEF3C7",
        "accent": "#10B981", "badge": "PLAYFUL",
    },
    "dark": {
        "bg": "#09090B", "card": "#18181B", "ink": "#FAFAFA",
        "muted": "#A1A1AA", "primary": "#DC2626", "soft": "#27272A",
        "accent": "#52525B", "badge": "DARK UI",
    },
    "default": {
        "bg": "#F7F7F8", "card": "#FFFFFF", "ink": "#171717",
        "muted": "#66666B", "primary": "#DC2626", "soft": "#F4F4F5",
        "accent": "#FCA5A5", "badge": "CONCEPT",
    },
}


class ImageGenError(Exception):
    def __init__(self, user_message: str, code: str = "image_error", status: int = 502):
        super().__init__(code)
        self.user_message = user_message
        self.code = code
        self.status = status


def _cache_dir(brief_id) -> Path:
    return Path(settings.MEDIA_ROOT) / "style_suggestions" / str(brief_id)


def find_cached_file(brief_id, point_id: int, choice_index: int) -> Path | None:
    folder = _cache_dir(brief_id)
    if not folder.is_dir():
        return None
    stem = f"{point_id}_{choice_index}"
    for ext in (".png", ".jpg", ".webp"):
        candidate = folder / f"{stem}{ext}"
        if candidate.is_file() and candidate.stat().st_size > 0:
            return candidate
    fallback = folder / f"{stem}_preview.png"
    if fallback.is_file() and fallback.stat().st_size > 0:
        return fallback
    return None


def _save_cached_file(brief_id, point_id: int, choice_index: int, data: bytes, mime_type: str, suffix: str = "") -> Path:
    folder = _cache_dir(brief_id)
    folder.mkdir(parents=True, exist_ok=True)
    ext = _EXT_BY_MIME.get((mime_type or "").lower(), ".png")
    target = folder / f"{point_id}_{choice_index}{suffix}{ext}"
    tmp = folder / f".{point_id}_{choice_index}{suffix}.tmp"
    tmp.write_bytes(data)
    os.replace(tmp, target)
    return target


def _pick_palette(label: str, desc: str) -> dict:
    text = f"{label} {desc}".lower()
    for key in ("luxury", "classic", "elegant", "vibrant", "bold", "minimal", "playful", "dark"):
        if key in text:
            return _STYLE_PALETTES[key]
    return _STYLE_PALETTES["default"]


def _load_font(size: int, bold: bool = False):
    from PIL import ImageFont

    font_name = "PlusJakartaSans-Bold.ttf" if bold else "PlusJakartaSans-Medium.ttf"
    font_path = Path(settings.BASE_DIR) / "static" / "fonts" / font_name
    if font_path.is_file():
        try:
            return ImageFont.truetype(str(font_path), size)
        except Exception:
            pass
    return ImageFont.load_default()


def _render_fallback_collage(brief, point, choice_index: int, choice: dict) -> Path:
    """Render a crisp 2x2 (4-panel) visual style moodboard PNG using Pillow."""
    from io import BytesIO
    from PIL import Image, ImageDraw

    label = (choice.get("label") or "Style Concept").strip()[:32]
    desc = (choice.get("description") or "").strip()[:70]
    pal = _pick_palette(label, desc)

    w, h = 1200, 740
    img = Image.new("RGB", (w, h), pal["bg"])
    draw = ImageDraw.Draw(img)

    f_title = _load_font(22, bold=True)
    f_med = _load_font(16, bold=True)
    f_sm = _load_font(13, bold=False)
    f_xs = _load_font(11, bold=True)

    pad = 26
    gap = 20
    pw = (w - pad * 2 - gap) // 2
    ph = (h - pad * 2 - gap) // 2

    def panel_box(col: int, row: int):
        x1 = pad + col * (pw + gap)
        y1 = pad + row * (ph + gap)
        x2 = x1 + pw
        y2 = y1 + ph
        draw.rounded_rectangle([x1, y1, x2, y2], radius=18, fill=pal["card"], outline=pal["accent"], width=2)
        return x1, y1, x2, y2

    # Panel 1: Hero Homepage Layout
    x1, y1, x2, y2 = panel_box(0, 0)
    draw.rounded_rectangle([x1 + 18, y1 + 16, x1 + 98, y1 + 38], radius=11, fill=pal["soft"])
    draw.text((x1 + 30, y1 + 20), "01 HERO", fill=pal["primary"], font=f_xs)
    for idx, nav in enumerate(("Home", "Shop", "About")):
        draw.text((x2 - 170 + idx * 54, y1 + 20), nav, fill=pal["muted"], font=f_xs)
    draw.line([x1 + 18, y1 + 52, x2 - 18, y1 + 52], fill=pal["soft"], width=2)
    draw.text((x1 + 24, y1 + 80), label, fill=pal["ink"], font=f_title)
    draw.text((x1 + 24, y1 + 114), (brief.title or "Client Project")[:34], fill=pal["muted"], font=f_sm)
    draw.rounded_rectangle([x1 + 24, y1 + 150, x1 + 156, y1 + 188], radius=19, fill=pal["primary"])
    draw.text((x1 + 48, y1 + 161), "Explore Style", fill="#FFFFFF" if pal["primary"] != "#E7D5C0" else "#18181B", font=f_xs)
    # Visual graphic box
    draw.rounded_rectangle([x2 - 205, y1 + 74, x2 - 24, y2 - 24], radius=14, fill=pal["primary"])
    draw.ellipse([x2 - 165, y1 + 98, x2 - 65, y1 + 198], fill=pal["accent"])
    draw.rounded_rectangle([x2 - 180, y2 - 96, x2 - 48, y2 - 44], radius=10, fill=pal["card"])
    draw.text((x2 - 162, y2 - 78), pal["badge"], fill=pal["ink"], font=f_xs)

    # Panel 2: Product / Content Grid
    x1, y1, x2, y2 = panel_box(1, 0)
    draw.rounded_rectangle([x1 + 18, y1 + 16, x1 + 112, y1 + 38], radius=11, fill=pal["soft"])
    draw.text((x1 + 30, y1 + 20), "02 LAYOUT GRID", fill=pal["primary"], font=f_xs)
    cw = (pw - 36 - 24) // 3
    for i in range(3):
        cx1 = x1 + 18 + i * (cw + 12)
        cx2 = cx1 + cw
        draw.rounded_rectangle([cx1, y1 + 58, cx2, y2 - 20], radius=12, fill=pal["soft"])
        thumb_color = (pal["primary"], pal["accent"], pal["ink"])[i]
        draw.rounded_rectangle([cx1 + 10, y1 + 68, cx2 - 10, y1 + 195], radius=9, fill=thumb_color)
        draw.rounded_rectangle([cx1 + 10, y1 + 210, cx2 - 36, y1 + 224], radius=6, fill=pal["ink"])
        draw.rounded_rectangle([cx1 + 10, y1 + 234, cx2 - 60, y1 + 245], radius=5, fill=pal["muted"])

    # Panel 3: Editorial Split & Typography
    x1, y1, x2, y2 = panel_box(0, 1)
    draw.rounded_rectangle([x1 + 18, y1 + 16, x1 + 120, y1 + 38], radius=11, fill=pal["soft"])
    draw.text((x1 + 30, y1 + 20), "03 TYPOGRAPHY", fill=pal["primary"], font=f_xs)
    draw.rounded_rectangle([x1 + 24, y1 + 62, x1 + 205, y2 - 26], radius=14, fill=pal["soft"])
    draw.text((x1 + 62, y1 + 132), "Aa", fill=pal["ink"], font=_load_font(56, bold=True))
    draw.text((x1 + 230, y1 + 78), "Heading Style", fill=pal["ink"], font=f_title)
    draw.text((x1 + 230, y1 + 114), "Clear visual hierarchy", fill=pal["muted"], font=f_med)
    draw.line([x1 + 230, y1 + 150, x2 - 28, y1 + 150], fill=pal["accent"], width=2)
    draw.text((x1 + 230, y1 + 168), (desc or "Balanced spacing & clean readability.")[:38], fill=pal["muted"], font=f_sm)
    draw.rounded_rectangle([x1 + 230, y1 + 210, x1 + 340, y1 + 240], radius=15, fill=pal["soft"])
    draw.text((x1 + 246, y1 + 218), pal["badge"], fill=pal["primary"], font=f_xs)

    # Panel 4: Color Palette & Direction
    x1, y1, x2, y2 = panel_box(1, 1)
    draw.rounded_rectangle([x1 + 18, y1 + 16, x1 + 116, y1 + 38], radius=11, fill=pal["soft"])
    draw.text((x1 + 30, y1 + 20), "04 PALETTE", fill=pal["primary"], font=f_xs)
    swatches = [pal["ink"], pal["primary"], pal["accent"], pal["soft"]]
    sw = (pw - 48 - 36) // 4
    for idx, color in enumerate(swatches):
        sx1 = x1 + 24 + idx * (sw + 12)
        sx2 = sx1 + sw
        draw.rounded_rectangle([sx1, y1 + 66, sx2, y1 + 186], radius=12, fill=color, outline=pal["accent"], width=1)
        draw.text((sx1 + 6, y1 + 198), color.upper(), fill=pal["muted"], font=f_xs)
    draw.rounded_rectangle([x1 + 24, y1 + 234, x2 - 24, y2 - 24], radius=12, fill=pal["soft"])
    draw.text((x1 + 40, y1 + 250), f"Direction: {label} · {brief.project_type or 'Website'}", fill=pal["ink"], font=f_sm)

    buf = BytesIO()
    img.save(buf, format="PNG")
    return _save_cached_file(brief.id, point.id, choice_index, buf.getvalue(), "image/png", suffix="_preview")


def build_collage_prompt(brief, point, choice: dict, vague_words: list[str]) -> str:
    label = (choice.get("label") or "").strip()
    desc = (choice.get("description") or "").strip()
    project_type = (brief.project_type or "website").strip()
    vague = ", ".join(vague_words) if vague_words else (point.quote or point.category)
    return (
        f"Create a clean 2x2 or 2x3 moodboard collage showing 4 to 6 distinct {label} visual design "
        f"examples for a {project_type} project titled \"{brief.title}\". "
        f"This helps a client understand what \"{vague}\" looks like when interpreted as \"{label}\". "
        f"Style notes: {desc or label}. "
        f"Show crisp, realistic UI screens, layouts, typography, and color palettes arranged neatly "
        f"in a grid with thin white gutters. No watermarks, no garbled text, high visual clarity."
    )


def _candidate_models() -> list[str]:
    primary = (getattr(settings, "GEMINI_IMAGE_MODEL", "") or "").strip()
    models = [primary] if primary else []
    for name in _FALLBACK_MODELS:
        if name not in models:
            models.append(name)
    return models


def _is_quota_error(exc: Exception) -> bool:
    code = getattr(exc, "code", None)
    text = f"{type(exc).__name__} {exc}".lower()
    return code == 429 or "resource_exhausted" in text or "quota" in text or "rate limit" in text


def generate_or_get_collage(brief, point, choice_index: int, choice: dict, vague_words: list[str]) -> tuple[Path, str]:
    """Return (path, source) where source is 'ai' or 'preview'. Fast and cached."""
    from django.core.cache import cache

    cached = find_cached_file(brief.id, point.id, choice_index)
    if cached is not None:
        source = "preview" if cached.name.endswith("_preview.png") else "ai"
        return cached, source

    quota_cooldown_key = "br:image_api_quota_cooldown"
    api_key = (getattr(settings, "GEMINI_IMAGE_API_KEY", "") or "").strip()
    if api_key and not cache.get(quota_cooldown_key):
        try:
            from google import genai
            from google.genai import types

            prompt = build_collage_prompt(brief, point, choice, vague_words)
            model = (getattr(settings, "GEMINI_IMAGE_MODEL", "") or "").strip() or _FALLBACK_MODELS[0]
            client = genai.Client(api_key=api_key, http_options=types.HttpOptions(timeout=8000))
            response = client.models.generate_content(
                model=model,
                contents=prompt,
                config=types.GenerateContentConfig(response_modalities=["IMAGE"]),
            )
            candidates = getattr(response, "candidates", None) or []
            parts = candidates[0].content.parts if candidates and candidates[0].content else []
            for part in parts:
                inline = getattr(part, "inline_data", None)
                if inline and getattr(inline, "data", None):
                    mime = getattr(inline, "mime_type", None) or "image/png"
                    return _save_cached_file(brief.id, point.id, choice_index, inline.data, mime), "ai"
        except Exception as exc:  # noqa: BLE001 - never stall or break the clarify page
            if _is_quota_error(exc):
                # Avoid stalling every visitor while the image API key is out of quota.
                cache.set(quota_cooldown_key, True, 300)
                logger.warning("Image generation quota exceeded; cooling down for 5 minutes.")
            else:
                logger.warning("Image generation unavailable: %s", type(exc).__name__)

    return _render_fallback_collage(brief, point, choice_index, choice), "preview"


def guess_mime(path: Path) -> str:
    return mimetypes.guess_type(str(path))[0] or "image/png"
