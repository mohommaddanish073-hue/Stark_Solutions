"""PDF export with ReportLab. A4, embedded font with the rupee sign, page numbers."""
import io
import re
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from functools import partial
from xml.sax.saxutils import escape

from django.conf import settings
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas as pdfcanvas
from reportlab.platypus import (
    BaseDocTemplate,
    Frame,
    KeepTogether,
    PageTemplate,
    Paragraph,
    Spacer,
    Table,
    TableStyle,
)

from briefs import models
from briefs.services import briefgen, image_gen, local, questions, rules, scoring

FONT_DIR = settings.BASE_DIR / "static" / "fonts"
FONT_REGULAR = "PlusJakartaSans-Medium"
FONT_SEMIBOLD = "PlusJakartaSans-SemiBold"
FONT_BOLD = "PlusJakartaSans-Bold"

INK = colors.HexColor("#171717")
MUTED = colors.HexColor("#66666B")
RED = colors.HexColor("#DC2626")
RED_BG = colors.HexColor("#FEF2F2")
RED_BORDER = colors.HexColor("#FECACA")
GREEN = colors.HexColor("#15803D")
GREEN_BG = colors.HexColor("#F0FDF4")
GREEN_BORDER = colors.HexColor("#BBF7D0")
AMBER = colors.HexColor("#B45309")
AMBER_BG = colors.HexColor("#FFFBEB")
AMBER_BORDER = colors.HexColor("#FDE68A")
SOFT_BG = colors.HexColor("#F4F4F5")
LINE = colors.HexColor("#E4E4E7")

CONTENT_WIDTH = A4[0] - 34 * mm
MARGIN_X = 17 * mm
_fonts_registered = False

_VAGUE_SET = {w.lower() for w in rules.VAGUE_WORDS}


def _register_fonts():
    global _fonts_registered
    if _fonts_registered:
        return
    pdfmetrics.registerFont(TTFont(FONT_REGULAR, str(FONT_DIR / "PlusJakartaSans-Medium.ttf")))
    pdfmetrics.registerFont(TTFont(FONT_SEMIBOLD, str(FONT_DIR / "PlusJakartaSans-SemiBold.ttf")))
    pdfmetrics.registerFont(TTFont(FONT_BOLD, str(FONT_DIR / "PlusJakartaSans-Bold.ttf")))
    pdfmetrics.registerFontFamily(
        FONT_REGULAR, normal=FONT_REGULAR, bold=FONT_SEMIBOLD, italic=FONT_REGULAR, boldItalic=FONT_SEMIBOLD
    )
    pdfmetrics.registerFontFamily(
        FONT_SEMIBOLD, normal=FONT_SEMIBOLD, bold=FONT_BOLD, italic=FONT_SEMIBOLD, boldItalic=FONT_BOLD
    )
    pdfmetrics.registerFontFamily(
        FONT_BOLD, normal=FONT_BOLD, bold=FONT_BOLD, italic=FONT_BOLD, boldItalic=FONT_BOLD
    )
    _fonts_registered = True


# --- Brand mark (vector) ------------------------------------------------------
def _star(c, cx, cy, r, color):
    k = r * 0.22
    path = c.beginPath()
    path.moveTo(cx, cy + r)
    path.curveTo(cx + k, cy + k, cx + k, cy + k, cx + r, cy)
    path.curveTo(cx + k, cy - k, cx + k, cy - k, cx, cy - r)
    path.curveTo(cx - k, cy - k, cx - k, cy - k, cx - r, cy)
    path.curveTo(cx - k, cy + k, cx - k, cy + k, cx, cy + r)
    path.close()
    c.setFillColor(color)
    c.drawPath(path, stroke=0, fill=1)


def _draw_mark(c, x, y, scale):
    c.saveState()
    c.translate(x, y)
    c.scale(scale, scale)

    path = c.beginPath()
    path.moveTo(24, 20)
    path.lineTo(42, 36)
    path.lineTo(28, 5)
    path.close()
    c.setFillColor(INK)
    c.drawPath(path, stroke=0, fill=1)

    path = c.beginPath()
    path.moveTo(21, 23)
    path.lineTo(42, 36)
    path.lineTo(24, 17)
    path.close()
    c.setFillColor(RED)
    c.drawPath(path, stroke=0, fill=1)

    path = c.beginPath()
    path.moveTo(5, 28)
    path.lineTo(42, 36)
    path.lineTo(22, 23)
    path.close()
    c.setFillColor(INK)
    c.drawPath(path, stroke=0, fill=1)

    c.setLineCap(1)
    c.setStrokeColor(RED)
    c.setLineWidth(3.2)
    orbit = c.beginPath()
    orbit.moveTo(4, 20)
    orbit.curveTo(1, 10, 15, 2, 30, 4)
    orbit.curveTo(39, 5, 46, 11, 45, 19)
    c.drawPath(orbit, stroke=1, fill=0)

    c.setStrokeColor(INK)
    c.setLineWidth(3.0)
    tip = c.beginPath()
    tip.moveTo(4.8, 25)
    tip.curveTo(2.8, 22, 2.0, 19, 3.2, 16)
    c.drawPath(tip, stroke=1, fill=0)

    _star(c, 38.5, 42, 3.3, INK)
    _star(c, 44, 40, 2.0, INK)
    c.restoreState()


def _draw_wordmark(c, x, y, size):
    c.setFont(FONT_BOLD, size)
    c.setFillColor(INK)
    c.drawString(x, y, "Brief")
    width = pdfmetrics.stringWidth("Brief", FONT_BOLD, size)
    c.setFillColor(RED)
    c.drawString(x + width, y, "Ready")


def _short(text: str, limit: int) -> str:
    text = re.sub(r"\s+", " ", (text or "").strip())
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "\u2026"


def _draw_fit_string(c, text: str, x: float, y: float, font_name: str, font_size: float, max_width: float, align: str = "left"):
    """Draw a full string without truncating it; shrink font slightly only if wider than max_width."""
    clean = re.sub(r"\s+", " ", (text or "").strip())
    size = font_size
    while size > 5.8 and pdfmetrics.stringWidth(clean, font_name, size) > max_width:
        size -= 0.4
    c.setFont(font_name, size)
    if align == "right":
        c.drawRightString(x, y, clean)
    else:
        c.drawString(x, y, clean)


def _draw_header(c, title: str, first: bool, status_label: str = "Draft"):
    width, height = A4
    top = height - 13 * mm
    _draw_mark(c, MARGIN_X, top - 2, 0.48)
    _draw_wordmark(c, MARGIN_X + 28, top + 2, 13.5)
    c.setFillColor(MUTED)
    right_label = f"Project Brief  \u00b7  {status_label}" if first else (title or "Untitled brief")
    max_w = max(80, width - 2 * MARGIN_X - 110)
    _draw_fit_string(c, right_label, width - MARGIN_X, top + 4, FONT_REGULAR, 8.2, max_w, align="right")
    c.setStrokeColor(LINE)
    c.setLineWidth(0.6)
    c.line(MARGIN_X, top - 9, width - MARGIN_X, top - 9)


class NumberedCanvas(pdfcanvas.Canvas):
    def __init__(self, *args, footer_title: str = "", **kwargs):
        self._footer_title = footer_title
        self._saved_page_states = []
        super().__init__(*args, **kwargs)

    def showPage(self):
        self._saved_page_states.append(dict(self.__dict__))
        self._startPage()

    def save(self):
        count = len(self._saved_page_states)
        for state in self._saved_page_states:
            self.__dict__.update(state)
            self._draw_footer(count)
            pdfcanvas.Canvas.showPage(self)
        pdfcanvas.Canvas.save(self)

    def _draw_footer(self, count: int):
        width, _height = A4
        self.saveState()
        self.setStrokeColor(LINE)
        self.setLineWidth(0.55)
        self.line(MARGIN_X, 14 * mm, width - MARGIN_X, 14 * mm)
        self.setFillColor(MUTED)
        footer_left = "BriefReady  \u00b7  " + (self._footer_title or "Untitled brief")
        max_w = max(100, width - 2 * MARGIN_X - 75)
        _draw_fit_string(self, footer_left, MARGIN_X, 9.8 * mm, FONT_REGULAR, 7.8, max_w, align="left")
        self.setFont(FONT_REGULAR, 7.8)
        self.drawRightString(width - MARGIN_X, 9.8 * mm, f"Page {self._pageNumber} of {count}")
        self.restoreState()


# --- Styles & UI helpers -----------------------------------------------------
def _styles():
    body = ParagraphStyle(
        "body", fontName=FONT_REGULAR, fontSize=8.9, leading=12.6, textColor=INK, spaceAfter=1.5
    )
    return {
        "title": ParagraphStyle(
            "title", fontName=FONT_BOLD, fontSize=17.5, leading=22, textColor=INK, spaceAfter=2
        ),
        "meta": ParagraphStyle(
            "meta", fontName=FONT_REGULAR, fontSize=8.3, leading=11.5, textColor=MUTED, spaceAfter=4
        ),
        "h2": ParagraphStyle(
            "h2", fontName=FONT_BOLD, fontSize=10.8, leading=14, textColor=INK, spaceBefore=9.5, spaceAfter=3.5
        ),
        "body": body,
        "body_bold": ParagraphStyle("body_bold", parent=body, fontName=FONT_SEMIBOLD),
        "bullet": ParagraphStyle(
            "bullet",
            parent=body,
            leftIndent=11,
            bulletIndent=1,
            bulletFontName=FONT_SEMIBOLD,
            bulletFontSize=8.9,
        ),
        "small": ParagraphStyle(
            "small", fontName=FONT_REGULAR, fontSize=7.7, leading=10.4, textColor=MUTED, spaceBefore=1
        ),
        "empty": ParagraphStyle(
            "empty", fontName=FONT_REGULAR, fontSize=8.6, leading=12, textColor=MUTED
        ),
        "th": ParagraphStyle(
            "th", fontName=FONT_BOLD, fontSize=7.8, leading=10.0, textColor=INK
        ),
        "metric_num": ParagraphStyle(
            "metric_num", fontName=FONT_BOLD, fontSize=13, leading=15, textColor=INK, alignment=1
        ),
        "metric_lbl": ParagraphStyle(
            "metric_lbl", fontName=FONT_REGULAR, fontSize=6.9, leading=8.8, textColor=MUTED, alignment=1
        ),
        "status_ok": ParagraphStyle(
            "status_ok", fontName=FONT_BOLD, fontSize=7.5, leading=9.8, textColor=GREEN
        ),
        "status_warn": ParagraphStyle(
            "status_warn", fontName=FONT_BOLD, fontSize=7.5, leading=9.8, textColor=AMBER
        ),
        "status_miss": ParagraphStyle(
            "status_miss", fontName=FONT_BOLD, fontSize=7.5, leading=9.8, textColor=RED
        ),
        "status_na": ParagraphStyle(
            "status_na", fontName=FONT_BOLD, fontSize=7.5, leading=9.8, textColor=MUTED
        ),
    }


def _para_text(text: str) -> str:
    return escape(str(text or "")).replace("\r\n", "\n").replace("\n", "<br/>")


def _norm(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (text or "").lower()).strip()


def _norm_url(url: str) -> str:
    return (url or "").strip().rstrip("/").lower()


def _dedupe_lines(lines: list[str]) -> list[str]:
    result = []
    seen = set()
    for line in lines:
        clean = " ".join(str(line or "").split()).strip()
        key = _norm(clean)
        if clean and key and key not in seen:
            seen.add(key)
            result.append(clean)
    return result


def _callout_box(flowables, bg=SOFT_BG, border=LINE, accent=None, pad_v: float = 6.5):
    table = Table([[flowables]], colWidths=[CONTENT_WIDTH])
    style = [
        ("BACKGROUND", (0, 0), (-1, -1), bg),
        ("BOX", (0, 0), (-1, -1), 0.65, border),
        ("LEFTPADDING", (0, 0), (-1, -1), 9),
        ("RIGHTPADDING", (0, 0), (-1, -1), 9),
        ("TOPPADDING", (0, 0), (-1, -1), pad_v),
        ("BOTTOMPADDING", (0, 0), (-1, -1), pad_v),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
    ]
    if accent is not None:
        style.append(("LINEBEFORE", (0, 0), (0, -1), 2.6, accent))
    table.setStyle(TableStyle(style))
    return table


def _styled_table(headers: list[str], rows: list[list], col_widths: list[float], styles):
    header_row = [Paragraph(escape(h), styles["th"]) for h in headers]
    table = Table([header_row] + rows, colWidths=col_widths, repeatRows=1)
    table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), SOFT_BG),
                ("LINEBELOW", (0, 0), (-1, 0), 0.75, LINE),
                ("BOX", (0, 0), (-1, -1), 0.55, LINE),
                ("INNERGRID", (0, 1), (-1, -1), 0.35, LINE),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LEFTPADDING", (0, 0), (-1, -1), 5),
                ("RIGHTPADDING", (0, 0), (-1, -1), 5),
                ("TOPPADDING", (0, 0), (-1, -1), 4),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
            ]
        )
    )
    return table


def _metrics_strip(metrics: dict, styles):
    cards = [
        ("Confirmed", str(metrics["confirmed_count"])),
        ("Unclear", str(metrics["unclear_count"])),
        ("Missing", str(metrics["missing_count"])),
        ("Unconfirmed Proposals", str(metrics["unconfirmed_proposals_count"])),
        ("Genuine Conflicts", str(metrics["genuine_conflicts_count"])),
        ("Open Questions", str(metrics["outstanding_questions_count"])),
    ]
    col_w = CONTENT_WIDTH / len(cards)
    row = [
        [Paragraph(val, styles["metric_num"]), Paragraph(escape(lbl), styles["metric_lbl"])]
        for lbl, val in cards
    ]
    table = Table([row], colWidths=[col_w] * len(cards))
    table.setStyle(
        TableStyle(
            [
                ("BOX", (0, 0), (-1, -1), 0.6, LINE),
                ("INNERGRID", (0, 0), (-1, -1), 0.4, LINE),
                ("BACKGROUND", (0, 0), (-1, -1), SOFT_BG),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("LEFTPADDING", (0, 0), (-1, -1), 4),
                ("RIGHTPADDING", (0, 0), (-1, -1), 4),
                ("TOPPADDING", (0, 0), (-1, -1), 5),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
            ]
        )
    )
    return table


def _image_flowable(path: str, max_width: float, max_height: float):
    from PIL import Image as PILImage
    from reportlab.platypus import Image as RLImage

    try:
        with PILImage.open(path) as raw:
            raw.load()
            if raw.mode in ("RGBA", "LA", "PA") or (raw.mode == "P" and "transparency" in raw.info):
                rgba = raw.convert("RGBA")
                image = PILImage.new("RGB", rgba.size, (255, 255, 255))
                image.paste(rgba, mask=rgba.split()[-1])
            else:
                image = raw.convert("RGB")
            width, height = image.size
            if width <= 0 or height <= 0:
                return None
            scale = min(max_width / width, max_height / height, 1.0)
            buffer = io.BytesIO()
            image.save(buffer, format="JPEG", quality=88)
            buffer.seek(0)
            return RLImage(buffer, width=width * scale, height=height * scale)
    except Exception:  # noqa: BLE001
        return None


def _video_box(name: str, caption: str, styles):
    lines = [Paragraph(escape(f"Video template: {name}"), styles["body"])]
    if caption:
        lines.append(Paragraph(escape(caption), styles["small"]))
    lines.append(Paragraph("Open this brief in BriefReady to play the video.", styles["small"]))
    return _callout_box(lines, bg=SOFT_BG, border=LINE)


# --- Deterministic classification & conflict engine --------------------------
_MEANINGLESS_EXACT = {
    "na", "n/a", "none", "nothing", "nil", "null", "tbd", "tbc", "todo",
    "idk", "i don't know", "dont know", "don't know", "not sure", "unsure",
    "maybe", "perhaps", "depends", "it depends", "later", "will decide later",
    "decide later", "we will see", "we'll see", "whatever", "anything", "any",
    "yes", "no", "ok", "okay", "k", "fine", "good", "nice", "great", "cool",
    "best", "same", "skip", "test", "testing", "abc", "xyz", "asdf", "qwerty",
    "foo", "bar", "blah", "stuff", "things", "something", "normal", "standard",
    "regular", "default", "basic", "usual", "simple", "modern", "clean", "sleek",
    "professional", "creative", "trendy", "minimal", "fast", "easy", "secure",
}

_KNOWN_FEATURES = (
    ("user login", "User login"),
    ("login", "User login"),
    ("sign up", "User registration / sign up"),
    ("registration", "User registration / sign up"),
    ("product pages", "Product pages"),
    ("product page", "Product pages"),
    ("product catalog", "Product catalog"),
    ("product listing", "Product listing"),
    ("online payment", "Online payment"),
    ("payment gateway", "Payment gateway integration"),
    ("checkout", "Checkout flow"),
    ("shopping cart", "Shopping cart"),
    ("cart", "Shopping cart"),
    ("wishlist", "Wishlist"),
    ("search", "Search"),
    ("filters", "Product filters"),
    ("filtering", "Product filters"),
    ("admin panel", "Admin panel"),
    ("admin dashboard", "Admin dashboard"),
    ("dashboard", "Dashboard"),
    ("order tracking", "Order tracking"),
    ("order history", "Order history"),
    ("reviews", "Customer reviews"),
    ("ratings", "Customer ratings"),
    ("coupons", "Coupons / discounts"),
    ("discounts", "Coupons / discounts"),
    ("contact form", "Contact form"),
    ("booking", "Booking system"),
    ("notifications", "Notifications"),
    ("email notifications", "Email notifications"),
    ("inventory", "Inventory management"),
    ("mobile responsive", "Mobile-responsive layout"),
    ("responsive", "Mobile-responsive layout"),
    ("seo", "SEO optimization"),
    ("analytics", "Analytics"),
    ("blog", "Blog"),
    ("chat", "Live chat / support"),
    ("multi-language", "Multi-language support"),
    ("multilingual", "Multi-language support"),
    ("dark mode", "Dark mode"),
    ("social login", "Social login"),
)

_CORE_REQUIRED_CHECKS = (
    (("budget", "price", "cost"), 2, "Budget", "What is the allocated budget for this project?"),
    (("deadline", "timeline", "launch", "delivery date"), 2, "Deadline", "What is the exact project launch deadline?"),
    (("definition of done", "acceptance", "done when"), 3, "Definition of done", "What must be working or delivered for the project to qualify as complete?"),
    (("revisions", "revision"), 4, "Revisions", "How many revision rounds are included?"),
    (("references", "reference", "inspiration"), 4, "References", "Can you provide 2 to 3 reference websites or visual examples you like?"),
)

_NEGATION_MARKERS = (
    "no ", "not ", "without ", "don't want", "dont want", "do not want",
    "skip ", "remove ", "drop ", "exclude ", "won't need", "wont need",
    "not needed", "not required", "never",
)


_REQUEST_ONLY_PATTERNS = (
    "provide link", "send link", "share link", "add link", "need link",
    "provide reference", "send reference", "share reference", "provide example",
    "send example", "share example", "will share", "will send", "i'll send",
    "i will send", "share later", "send later", "provide later", "to be shared",
    "to be provided", "ask client", "upload later", "coming soon",
)


def _has_url(text: str) -> bool:
    return bool(re.search(r"https?://\S+", text or "", flags=re.I))


def _is_request_only_answer(text: str) -> bool:
    """Return True if an option only asks for something (e.g. 'Provide Links') instead of answering."""
    lower = " ".join((text or "").lower().split()).strip(" .!?,;:-_")
    if not lower:
        return False
    if _has_url(lower):
        return False
    return any(pat in lower for pat in _REQUEST_ONLY_PATTERNS)


def _is_reference_category(category: str) -> bool:
    cat = (category or "").lower()
    return "reference" in cat or "inspiration" in cat


def _is_vague_phrase(text: str) -> bool:
    """Return True if the text is primarily vague words (e.g. 'modern and clean')."""
    raw = (text or "").strip()
    if not raw:
        return False
    hits = rules.find_vague_words(raw)
    if not hits:
        return False
    tokens = [t for t in re.findall(r"[a-z0-9]+", raw.lower()) if t not in {"and", "or", "a", "an", "the", "very", "quite", "really", "with"}]
    vague_tokens = {t for h in hits for t in re.findall(r"[a-z0-9]+", h["word"].lower())}
    return bool(tokens) and (len(vague_tokens) / len(tokens)) >= 0.5


NOT_DECIDED_VALUE = "Not decided yet / None"
NO_REFERENCES_VALUE = "No references"


def _is_not_decided(text: str) -> bool:
    low = (text or "").strip().lower()
    return low in (NOT_DECIDED_VALUE.lower(), NO_REFERENCES_VALUE.lower())


def _is_selected_choice(point, answer: str) -> bool:
    """True if answer matches one of point.choices' labels (not a request-only action)."""
    ans = (answer or "").strip().lower()
    if not ans or _is_request_only_answer(ans):
        return False
    for ch in getattr(point, "choices", None) or []:
        label = (ch.get("label") or "").strip().lower()
        if label and label == ans:
            return True
    return False


def _is_meaningless_answer(text: str) -> bool:
    """Return True for blank, junk, keyboard-mash, non-answer, request-only, or purely vague replies."""
    raw = " ".join((text or "").split()).strip()
    if not raw:
        return True
    if _is_not_decided(raw):
        return False
    if _is_request_only_answer(raw):
        return True
    lower = raw.lower().strip(" .!?,;:-_")
    if not lower or lower in _MEANINGLESS_EXACT:
        return True
    if not re.search(r"[a-z0-9]", lower):
        return True
    # Purely repeated single character (e.g. "aaaa", "----")
    alpha = re.sub(r"[^a-z]", "", lower)
    if alpha and len(set(alpha)) == 1 and len(alpha) >= 2:
        return True
    # Very short answer unless it contains digits (e.g. "2", "3x")
    if len(lower) < 3 and not re.search(r"\d", lower):
        return True
    # Reject keyboard-mash strings (e.g. "asdfgh", "qwertyui", "zxcvbn")
    if " " not in lower and any(mash in lower for mash in ("asdf", "qwerty", "zxcv", "hjkl")):
        return True
    # Random consonant-only mash (e.g. "bcdfgh", "xzwqp")
    if len(alpha) >= 5 and " " not in lower and not re.search(r"[aeiou]", alpha):
        return True
    # Reject generic filler phrases like "we will talk about it later"
    if any(p in lower for p in ("don't know", "dont know", "not sure", "decide later", "figure it out later", "up to you", "you decide")):
        return True
    # Answer consisting solely of vague words (e.g. "modern and clean")
    if _is_vague_phrase(raw):
        return True
    return False


def _strip_category_prefix(category: str, text: str) -> str:
    """Remove redundant leading 'Category: ' prefix from a requirement or section line."""
    clean = " ".join(str(text or "").split()).strip()
    cat = (category or "").strip()
    if cat and clean.lower().startswith(cat.lower() + ":"):
        return clean[len(cat) + 1:].strip()
    # Also strip common generic prefixes if present
    for prefix in ("objective:", "audience:", "budget:", "deadline:", "revisions:", "visual style:", "modern:", "style:", "references:", "deliverables:"):
        if clean.lower().startswith(prefix):
            return clean[len(prefix):].strip()
    return clean


def _dedupe_values(lines: list[str], category: str = "") -> list[str]:
    """Deduplicate lines after stripping redundant category prefixes."""
    result = []
    seen = set()
    for line in lines:
        clean = _strip_category_prefix(category, line) if category else _strip_category_prefix("", line)
        key = _norm(re.sub(r"(?<=\d),(?=\d)", "", clean))
        if clean and key and key not in seen:
            seen.add(key)
            result.append(clean)
    return result


def _detect_category(brief, points) -> str:
    """Detect project category from CONFIRMED Deliverables and Objective points (not raw text).

    Falls back to brief.project_type if nothing is confirmed yet.
    So a cafe website with a menu page stays 'Website', while confirmed Deliverables
    listing logo, menu and signage produce 'Logo, Menu & Signage'.
    """
    confirmed_parts = []
    has_links = brief.links.exists() if getattr(brief, "pk", None) else False
    has_ref_imgs = brief.ui_templates.filter(kind="image").exists() if getattr(brief, "pk", None) else False
    for p in points:
        cat_l = (p.category or "").strip().lower()
        if cat_l in ("objective", "deliverables", "deliverable", "deliverables/features", "features"):
            if _classify_point(p, has_brief_links=has_links, has_ref_images=has_ref_imgs) == "confirmed":
                val = (p.answer if p.answer_source == models.Point.SOURCE_CLIENT and p.answer else p.value) or ""
                if val.strip():
                    confirmed_parts.append(val.strip())

    if not confirmed_parts:
        raw_type = (brief.project_type or "").strip()
        return raw_type if raw_type and raw_type.lower() != "other" else "General Project"

    text = " ".join(confirmed_parts).lower()
    checks = [
        ("E-commerce Website", ("e-commerce", "ecommerce", "online store", "online shop", "shopping cart")),
        ("Mobile App", ("mobile app", "ios app", "android app", "flutter", "react native")),
        ("Web Application", ("web app", "saas", "dashboard", "portal", "crm")),
        ("Website", ("website", "web site", "landing page", "portfolio", "brochure site", "blog")),
        ("Logo", ("logo",)),
        ("Menu", ("menu",)),
        ("Signage", ("signage", "sign board", "signboard", "storefront sign")),
        ("Packaging", ("packaging", "box design", "label design")),
        ("Thumbnail Design", ("thumbnail", "youtube cover")),
        ("Video Editing", ("video editing", "reel", "promo video", "short video")),
        ("Graphic Design", ("poster", "flyer", "banner", "brochure", "social media post")),
        ("Writing", ("copywriting", "article", "content writing")),
    ]
    found = []
    is_web = any(k in text for k in ("website", "web site", "web app", "online store", "e-commerce", "ecommerce", "landing page", "portal"))
    for label, kws in checks:
        # Don't add "Menu" (print design) just because a website has a "menu page".
        if label == "Menu" and is_web:
            continue
        if any(re.search(r"\b" + re.escape(kw) + r"\b", text) for kw in kws):
            found.append(label)

    # Deduplicate overlapping web labels
    if "E-commerce Website" in found and "Website" in found:
        found.remove("Website")
    if "Web Application" in found and "Website" in found:
        found.remove("Website")

    if not found:
        raw_type = (brief.project_type or "").strip()
        return raw_type if raw_type and raw_type.lower() != "other" else "General Project"
    if len(found) == 1:
        return "Logo Design" if found[0] == "Logo" else found[0]
    if len(found) == 2:
        return f"{found[0]} & {found[1]}"
    return ", ".join(found[:-1]) + f" & {found[-1]}"


def _section_key_for_point(category: str, value: str = "") -> str:
    """Map a point/answer accurately to its PDF specification section."""
    cat = (category or "").lower().strip()
    val = (value or "").lower().strip()
    # Style / vague aesthetic words ALWAYS belong in Design Preferences
    if any(k in cat for k in ("visual", "style", "modern", "aesthetic", "theme", "tone", "look", "feel", "minimal", "bold", "elegant", "colour", "color", "design", "creative", "brand", "mood")):
        return "creative_direction"
    if any(k in cat for k in ("budget", "price", "cost", "pricing", "fee", "rate")):
        return "budget"
    if any(k in cat for k in ("deadline", "timeline", "launch", "delivery", "due date", "schedule")):
        return "deadline"
    if any(k in cat for k in ("revision", "change", "feedback round", "edits")):
        return "revisions"
    if any(k in cat for k in ("definition of done", "acceptance", "sign off", "sign-off")):
        return "definition_of_done"
    if any(k in cat for k in ("payment", "hosting", "domain", "platform", "tech", "stack", "integration", "spec", "format", "dimension", "size", "content owner", "number of", "seo", "performance", "speed", "security")):
        return "specifications"
    if any(k in cat for k in ("audience", "customer", "target")):
        return "audience"
    if any(k in cat for k in ("reference", "inspiration", "link", "example", "moodboard")):
        return "references"
    if any(k in cat for k in ("objective", "goal", "purpose", "aim")):
        return "objective"
    # Fallback: check if value itself describes visual design
    if any(k in val for k in ("minimalist", "bold and vibrant", "classic and elegant", "editorial", "palette", "typography", "serif")):
        return "creative_direction"
    return "features"


def _extract_request_features(original_request: str, existing_points: list) -> list[dict]:
    """Extract every concrete feature mentioned in the original request as its own requirement."""
    req = (original_request or "").strip()
    if not req:
        return []
    req_lower = req.lower()
    existing_norms = {
        _norm(p.category) for p in existing_points
    } | {
        _norm(p.value) for p in existing_points if p.value
    } | {
        _norm(p.quote) for p in existing_points if p.quote
    }

    found = []
    seen_labels = set()

    def already_covered(label: str, phrase: str) -> bool:
        nl, np = _norm(label), _norm(phrase)
        if nl in seen_labels:
            return True
        for ex in existing_norms:
            if not ex:
                continue
            if nl and (nl == ex or nl in ex or ex in nl):
                return True
            if np and (np == ex or np in ex):
                return True
        return False

    # 1. Check well-known concrete features
    for phrase, label in _KNOWN_FEATURES:
        match = re.search(r"\b" + re.escape(phrase) + r"\b", req_lower)
        if not match:
            continue
        if already_covered(label, phrase):
            continue
        exact_quote = req[match.start():match.end()]
        seen_labels.add(_norm(label))
        found.append({
            "category": label,
            "value": exact_quote.capitalize(),
            "status": "confirmed",
            "quote": exact_quote,
            "evidence": f'Original request quote: "{exact_quote}"',
            "is_virtual": True,
        })

    # 2. Check comma/'and'-separated items introduced by "with ..." or "including ..."
    for m in re.finditer(r"\b(?:with|including|includes|need|features?)\s+([^.?!;]+)", req, flags=re.I):
        clause = m.group(1).strip()
        parts = re.split(r",\s*|\s+and\s+", clause)
        for raw_part in parts:
            part = re.sub(r"^(?:a|an|the|some|good|nice|modern|simple|basic)\s+", "", raw_part.strip(), flags=re.I).strip()
            if not part or len(part) < 4 or len(part) > 48:
                continue
            if re.search(r"\b(?:budget|rs\.?|inr|usd|\$|deadline|month|week|year|my|business|for)\b", part, flags=re.I):
                continue
            if _is_meaningless_answer(part):
                continue
            label = part[:1].upper() + part[1:]
            if already_covered(label, part):
                continue
            seen_labels.add(_norm(label))
            found.append({
                "category": label,
                "value": part,
                "status": "confirmed",
                "quote": raw_part.strip(),
                "evidence": f'Original request quote: "{raw_part.strip()}"',
                "is_virtual": True,
            })
    return found


def _has_client_evidence(point) -> bool:
    if point.quote_verified:
        return True
    if point.answer_source == models.Point.SOURCE_CLIENT and (point.answer or "").strip():
        return not _is_meaningless_answer(point.answer)
    return False


def _classify_point(point, has_brief_links: bool = False, has_ref_images: bool = False) -> str:
    """Deterministic classification aligned with scoring.compute_score():
    'confirmed' | 'unclear' | 'missing' | 'na'.
    """
    if point.status == models.Point.STATUS_NA:
        return "na"
    # References accept a URL, an uploaded image, OR explicit 'No references' / 'Not decided yet / None'
    if _is_reference_category(point.category):
        if (
            has_brief_links
            or has_ref_images
            or _has_url(point.answer)
            or _has_url(point.quote)
            or _has_url(point.value)
            or (point.answer_source == models.Point.SOURCE_CLIENT and _is_not_decided(point.answer))
        ):
            return "confirmed"
        return "missing"
    # Client-answered points: action options (like 'Provide Links') never count.
    # Selected suggested options are Confirmed ONLY when 'The client' chose them
    # (skipping vague checks on option labels like 'Modern' or 'Vintage').
    # Typed answers still run vague/meaningless checks.
    if point.answer_source == models.Point.SOURCE_CLIENT and (point.answer or "").strip():
        if _is_request_only_answer(point.answer):
            return "missing" if point.status == models.Point.STATUS_MISSING else "unclear"
        if _is_selected_choice(point, point.answer) or _is_not_decided(point.answer):
            return "confirmed"
        if _is_meaningless_answer(point.answer):
            return "unclear"
        return "confirmed"
    if point.status == models.Point.STATUS_MISSING:
        return "missing"
    if point.status == models.Point.STATUS_CONFIRMED and (point.quote_verified or point.answer_source == models.Point.SOURCE_CLIENT):
        return "confirmed"
    return "unclear"


def _is_truly_confirmed(point, has_brief_links: bool = False) -> bool:
    return _classify_point(point, has_brief_links=has_brief_links) == "confirmed"


def _extract_numeric_tokens(text: str) -> set[str]:
    return {t.replace(",", "") for t in re.findall(r"\d[\d,]*(?:\.\d+)?", text or "")}


def _detect_genuine_conflicts(point, original_request: str = "") -> list[dict]:
    """Flag a conflict when a client answer contradicts the original request or confirmed value.

    - Freelancer proposals NEVER create a conflict.
    - Refining vague original wording (e.g. 'modern' -> 'Minimalist') is NOT a conflict.
    - Rejects meaningless answers (they stay Unclear instead of creating noise).
    """
    if point.answer_source != models.Point.SOURCE_CLIENT or not (point.answer or "").strip():
        return []
    answer = point.answer.strip()
    if _is_meaningless_answer(answer):
        return []

    original = (point.value or "").strip()
    quote = (point.quote or "").strip() if point.quote_verified else ""
    base = quote or original
    req_lower = (original_request or "").lower()
    ans_lower = answer.lower()
    cat_lower = (point.category or "").lower()

    # Check direct negation against a confirmed feature/statement in the request
    if base and not _is_vague_phrase(base):
        if any(neg in ans_lower for neg in _NEGATION_MARKERS):
            base_is_neg = any(neg in base.lower() for neg in _NEGATION_MARKERS)
            if not base_is_neg:
                return [{
                    "category": point.category,
                    "value_a": base,
                    "source_a": "Original client request" if quote else "Recorded requirement value",
                    "value_b": answer,
                    "source_b": f"Client clarification ({point.answer_at:%d %b %Y})" if point.answer_at else "Client clarification",
                    "decision": f"Confirm whether {point.category.lower()} should be included: \"{base}\" or \"{answer}\".",
                }]

    # If point had no base, look for explicit budget/amount in original request when category is budget
    if not base and cat_lower in ("budget", "price", "cost") and req_lower:
        amounts = rules.find_amounts(original_request)
        if amounts:
            base = amounts[0]["text"]
            quote = base

    if not base:
        return []

    # Refining vague words (e.g. "modern and clean" -> "Minimalist") is clarification, not conflict.
    if _is_vague_phrase(base):
        return []

    nb, na = _norm(base), _norm(answer)
    if not nb or not na or nb == na or nb in na or na in nb:
        return []

    base_nums = _extract_numeric_tokens(base)
    ans_nums = _extract_numeric_tokens(answer)
    numeric_clash = bool(base_nums and ans_nums and base_nums != ans_nums)

    base_dates = {d["text"].lower() for d in rules.find_dates(base)}
    ans_dates = {d["text"].lower() for d in rules.find_dates(answer)}
    date_clash = bool(base_dates and ans_dates and base_dates != ans_dates)

    if numeric_clash or date_clash:
        return [{
            "category": point.category,
            "value_a": base,
            "source_a": "Original client request" if quote else "Recorded requirement value",
            "value_b": answer,
            "source_b": f"Client clarification ({point.answer_at:%d %b %Y})" if point.answer_at else "Client clarification",
            "decision": f"Confirm which {point.category.lower()} applies: \"{base}\" or \"{answer}\".",
        }]

    if cat_lower in ("budget", "deadline", "timeline", "price", "cost", "revisions", "payment methods", "platform"):
        return [{
            "category": point.category,
            "value_a": base,
            "source_a": "Original client request" if quote else "Recorded requirement value",
            "value_b": answer,
            "source_b": f"Client clarification ({point.answer_at:%d %b %Y})" if point.answer_at else "Client clarification",
            "decision": f"Confirm the final {point.category.lower()} between \"{base}\" and \"{answer}\".",
        }]

    return []


def _collect_all_conflicts(points, original_request: str = "") -> list[dict]:
    conflicts = []
    seen = set()
    for point in points:
        for item in _detect_genuine_conflicts(point, original_request=original_request):
            key = (_norm(item["category"]), _norm(item["value_a"]), _norm(item["value_b"]))
            if key not in seen:
                seen.add(key)
                conflicts.append(item)
    return conflicts


def _build_outstanding_questions(brief, points, conflicts: list[dict]) -> list[dict]:
    """Generate actual prioritised questions from conflicts and unresolved requirements.

    Never returns empty while critical requirements remain unresolved.
    """
    rows = []
    seen_q = set()

    def add_row(priority_rank: int, priority_label: str, category: str, status: str, text: str):
        clean_q = " ".join((text or "").split()).strip()
        key = _norm(clean_q)
        if not clean_q or key in seen_q:
            return
        seen_q.add(key)
        rows.append({
            "rank": priority_rank,
            "priority": priority_label,
            "category": category,
            "status": status,
            "question": clean_q,
        })

    # 1. Genuine conflicts are highest priority.
    for c in conflicts:
        add_row(0, "P1", c["category"], "Conflict", c["decision"])

    # 2. All unresolved points (Missing and Unclear). Pending proposals do NOT count as answers.
    q_by_point = {}
    for q in brief.questions.all():
        if q.point_id and q.point_id not in q_by_point:
            q_by_point[q.point_id] = q.text

    def impact_priority(point) -> int:
        cat = (point.category or "").lower()
        if any(k in cat for k in ("objective", "deliverable", "scope")):
            return 1
        if any(k in cat for k in ("budget", "deadline", "timeline", "price")):
            return 2
        if any(k in cat for k in ("definition of done", "acceptance", "feature", "page", "dashboard", "specification")):
            return 3
        if any(k in cat for k in ("revision", "reference")):
            return 4
        return max(1, min(5, int(point.priority or 3)))

    unresolved_cats = set()
    confirmed_cats = set()
    for p in points:
        cls = _classify_point(p)
        cat_norm = _norm(p.category)
        if cls == "confirmed":
            confirmed_cats.add(cat_norm)
            continue
        if cls == "na":
            continue
        unresolved_cats.add(cat_norm)
        rank = impact_priority(p)
        status_text = "Missing" if cls == "missing" else "Unclear"
        text = q_by_point.get(p.id) or questions.plain_question(brief, p)
        add_row(rank, f"P{rank}", p.category, status_text, text)

    # 3. Only add core project decisions when they are NOT already tracked as a point
    # AND the brief is not already 100% resolved on its active points.
    has_unresolved_points = any(_classify_point(p) in ("unclear", "missing") for p in points)
    if has_unresolved_points:
        core_checks = [
            (("budget", "price", "cost"), 2, "Budget", "What is the allocated budget for this project?"),
            (("deadline", "timeline", "launch"), 2, "Deadline", "What is the exact project launch deadline?"),
            (("definition of done", "acceptance"), 3, "Definition of done", "What must be working or delivered for the project to qualify as complete?"),
            (("revisions", "revision"), 4, "Revisions", "How many revision rounds are included?"),
            (("references", "reference"), 4, "References", "Can you provide 2 to 3 reference websites or visual examples you like?"),
        ]
        for aliases, rank, label, default_q in core_checks:
            has_confirmed = any(any(a in c for a in aliases) for c in confirmed_cats)
            already_listed = any(any(a in _norm(r["category"]) for a in aliases) for r in rows)
            if not has_confirmed and not already_listed:
                add_row(rank, f"P{rank}", label, "Missing", default_q)

    # 4. Custom standalone questions.
    for q in brief.questions.filter(point__isnull=True):
        add_row(3, "P3", "Additional", "Open", q.text)

    rows.sort(key=lambda r: (r["rank"], 0 if r["status"] == "Conflict" else (1 if r["status"] == "Missing" else 2)))
    return rows


def _compute_metrics(brief, points, conflicts: list[dict], outstanding_q: list[dict], extra_features: list[dict] | None = None) -> dict:
    """Single source of truth: delegates counts and score directly to scoring.compute_score()."""
    has_links = brief.links.exists()
    has_ref_imgs = brief.ui_templates.filter(kind="image").exists()
    shared = scoring.compute_score(points)
    confirmed_count = shared["counts"]["confirmed"]
    unclear_count = shared["counts"]["unclear"]
    missing_count = shared["counts"]["missing"]
    na_count = shared["counts"]["na"]
    applicable = shared["applicable"]
    percent = shared["percent"] if shared["percent"] is not None else 0
    remaining_open = shared["remaining_open"]

    pending_proposals = [
        (p, pr)
        for p in points
        if _classify_point(p, has_brief_links=has_links, has_ref_images=has_ref_imgs) in ("unclear", "missing")
        for pr in p.pending_proposals()
        if (pr.text or "").strip() and not _is_meaningless_answer(pr.text)
    ]

    # Never report core_missing_labels when remaining_open == 0 (PDF must match app: 0 Missing, 0 Unclear).
    core_missing_labels = []
    if remaining_open > 0:
        point_cats_norm = {_norm(p.category) for p in points}
        for aliases, _rank, label, _q in _CORE_REQUIRED_CHECKS:
            if not any(any(a in c for a in aliases) for c in point_cats_norm):
                core_missing_labels.append(label)

    genuinely_approved = (
        applicable > 0
        and remaining_open == 0
        and len(pending_proposals) == 0
        and percent == 100
    )

    if genuinely_approved:
        status_label = "Approved"
        status_detail = "Approved (all applicable requirements confirmed)"
    else:
        status_label = "Draft"
        status_detail = "Draft (pending client confirmation)"

    return {
        "confirmed_count": confirmed_count,
        "unclear_count": unclear_count,
        "missing_count": missing_count,
        "core_missing_labels": core_missing_labels,
        "na_count": na_count,
        "applicable": applicable,
        "percent": percent,
        "remaining_open": remaining_open,
        "unconfirmed_proposals_count": len(pending_proposals),
        "genuine_conflicts_count": len(conflicts),
        "outstanding_questions_count": len(outstanding_q),
        "pending_proposals": pending_proposals,
        "genuinely_approved": genuinely_approved,
        "status_label": status_label,
        "status_detail": status_detail,
    }


def _evidence_text(point, has_brief_links: bool = False) -> str:
    cls = _classify_point(point, has_brief_links=has_brief_links)
    if _is_reference_category(point.category) and cls == "missing":
        return "No reference URL or image provided yet. Requests like 'Provide Links' do not count as an answer."
    if cls == "missing":
        return "Not provided in the original client request."
    if point.answer_source == models.Point.SOURCE_CLIENT and (point.answer or "").strip():
        when = f" ({point.answer_at:%d %b %Y})" if point.answer_at else ""
        if _is_meaningless_answer(point.answer):
            return f"Rejected answer{when}: \"{point.answer.strip()}\" (kept Unclear)."
        return f"Client clarification{when}: \"{point.answer.strip()}\""
    if point.quote_verified:
        return f"Original request quote: \"{point.quote.strip()}\""
    if (point.answer or "").strip() and point.answer_source == models.Point.SOURCE_USER:
        return "No client evidence. Only an unconfirmed freelancer suggestion exists."
    return "No verified source quote recorded."


def _section_lookup(sections: list[dict]) -> dict[str, dict]:
    return {str(s.get("key") or ""): s for s in sections}


def _section_text_items(section: dict | None) -> list[dict]:
    if not section:
        return []
    return [
        item
        for item in (section.get("items") or [])
        if (item.get("text") or "").strip() or (item.get("done_when") or "").strip()
    ]


# --- PDF section builders ----------------------------------------------------
def _render_style_card_flowable(style_label: str, brand_name: str, styles):
    """Draw a clean vector preview card in the PDF when no cached style image exists on disk."""
    lower = (style_label or "").lower()
    if "bold" in lower:
        bg, fg, accent, note = colors.HexColor("#111111"), colors.white, colors.HexColor("#BEF264"), "High-contrast bold cards with energetic hover lift & Add to cart bounce"
    elif "elegant" in lower or "classic" in lower or "luxury" in lower:
        bg, fg, accent, note = colors.HexColor("#2E241E"), colors.HexColor("#FAF7F2"), colors.HexColor("#D9B382"), "Warm boutique layout with frosted glass navbar & slow image zoom"
    else:
        bg, fg, accent, note = colors.HexColor("#FAF9F7"), colors.HexColor("#18181B"), colors.HexColor("#57534E"), "Calm, roomy layout with soft scroll fade-in"
    brand_style = ParagraphStyle("pv_brand", fontName=FONT_BOLD, fontSize=11, leading=13, textColor=accent)
    title_style = ParagraphStyle("pv_title", fontName=FONT_BOLD, fontSize=12.5, leading=16, textColor=fg)
    note_style = ParagraphStyle("pv_note", fontName=FONT_REGULAR, fontSize=8.5, leading=12, textColor=fg)
    inner = [
        Paragraph(escape((brand_name or "YOUR STORE").upper()), brand_style),
        Spacer(1, 3),
        Paragraph(escape(f"Selected visual style: {style_label}"), title_style),
        Spacer(1, 2),
        Paragraph(escape(note), note_style),
    ]
    card = Table([[inner]], colWidths=[CONTENT_WIDTH * 0.9])
    card.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), bg),
        ("BOX", (0, 0), (-1, -1), 0.9, accent),
        ("LINEBEFORE", (0, 0), (0, -1), 3.5, accent),
        ("LEFTPADDING", (0, 0), (-1, -1), 12),
        ("RIGHTPADDING", (0, 0), (-1, -1), 12),
        ("TOPPADDING", (0, 0), (-1, -1), 10),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 10),
    ]))
    return card


def _selected_style_image_block(brief, points, styles, has_brief_links: bool = False):
    """Return flowables embedding the client's selected visual style image directly under Visual style."""
    style_pts = [
        p for p in points
        if _section_key_for_point(p.category, p.answer or p.value) == "creative_direction"
    ]
    for p in style_pts:
        cls = _classify_point(p, has_brief_links=has_brief_links)
        if cls != "confirmed":
            continue
        chosen_label = (p.answer or p.confirmed_value or "").strip()
        if not chosen_label or _is_meaningless_answer(chosen_label):
            continue
        chosen_idx = None
        choices = p.choices or []
        if choices:
            for i, ch in enumerate(choices):
                lbl = (ch.get("label") or "").strip()
                if lbl and lbl.lower() == chosen_label.lower():
                    chosen_idx = i
                    break
        candidate_indices = [chosen_idx] if chosen_idx is not None else []
        if chosen_idx is not None:
            path = image_gen.find_cached_file(brief.id, p.id, chosen_idx)
            if path is not None:
                flowable = _image_flowable(str(path), CONTENT_WIDTH * 0.9, 78 * mm)
                if flowable is not None:
                    cap_label = (choices[chosen_idx].get("label") if chosen_idx < len(choices) else "") or chosen_label
                    return [
                        Paragraph(f"<b>Visual style image ({escape(cap_label)}):</b>", styles["body"]),
                        Spacer(1, 3),
                        flowable,
                        Spacer(1, 2),
                    ]
        # Fallback: uploaded template image linked to this style point
        tpl = brief.ui_templates.filter(point=p, kind="image").first()
        if tpl is not None:
            try:
                flowable = _image_flowable(tpl.file.path, CONTENT_WIDTH * 0.9, 78 * mm)
            except Exception:  # noqa: BLE001
                flowable = None
            if flowable is not None:
                return [
                    Paragraph(f"<b>Visual style image ({escape(chosen_label)}):</b>", styles["body"]),
                    Spacer(1, 3),
                    flowable,
                    Spacer(1, 2),
                ]
        # Guaranteed crisp vector style preview card matching the client's chosen style
        return [
            Paragraph("<b>Visual style preview:</b>", styles["body"]),
            Spacer(1, 3),
            _render_style_card_flowable(chosen_label, brief.title or "Your Store", styles),
            Spacer(1, 2),
        ]
    return []


def _split_pages_from_text(text: str) -> list[str]:
    """Split a deliverable description mentioning multiple pages into separate checklist rows."""
    raw = (text or "").strip()
    if not raw or "page" not in raw.lower():
        return []
    m = re.search(r"(?:pages?\s*[:\-]|with\s+)([^.?!;]+?)(?:\s+pages?)?(?:[.?!;]|$)", raw, flags=re.I)
    if not m:
        return []
    chunk = m.group(1)
    if "," not in chunk and " and " not in chunk.lower():
        return []
    pages = []
    for part in re.split(r",\s*|\s+and\s+", chunk, flags=re.I):
        clean = re.sub(r"\bpages?\b", "", part, flags=re.I).strip(" :-–—")
        clean = re.sub(r"^(?:a|an|the)\s+", "", clean, flags=re.I).strip()
        if clean and 2 <= len(clean) <= 36 and not _is_meaningless_answer(clean):
            pages.append(clean[:1].upper() + clean[1:] + " page")
    return pages if len(pages) >= 2 else []


def _build_deliverables(story, sections_map, points, styles, extra_features: list[dict] | None = None, has_brief_links: bool = False):
    heading = Paragraph("6. Deliverables Checklist", styles["h2"])
    items = _section_text_items(sections_map.get("deliverables"))
    seen_titles = set()
    rows = []

    def add_deliverable(title: str, desc: str, done_when: str, status_text: str, st_style):
        clean_title = _strip_category_prefix("", title).strip()
        key = _norm(clean_title)
        if not key or key in seen_titles:
            return
        seen_titles.add(key)
        box = Table([[""]], colWidths=[3.4 * mm], rowHeights=[3.4 * mm])
        box.setStyle(TableStyle([("BOX", (0, 0), (-1, -1), 0.75, INK), ("BACKGROUND", (0, 0), (-1, -1), colors.white)]))
        detail_parts = [Paragraph(f"<b>{escape(clean_title)}</b>", styles["body"])]
        if desc and _norm(desc) != key:
            detail_parts.append(Paragraph(_para_text(desc), styles["small"]))
        rows.append([
            box,
            detail_parts,
            Paragraph(_para_text(done_when or "To be confirmed"), styles["small"]),
            Paragraph(escape(status_text), st_style),
        ])

    # Include extracted concrete features from original request (each listed once)
    for feat in extra_features or []:
        add_deliverable(
            feat["category"],
            "",
            "Confirmed in original request",
            "Pending",
            styles["status_ok"],
        )

    # Track which point categories are genuinely client-confirmed
    confirmed_cats = {
        _norm(p.category)
        for p in points
        if _classify_point(p, has_brief_links=has_brief_links) == "confirmed"
    }

    for item in items:
        raw = (item.get("text") or "").strip()
        if not raw or raw.lower() == "to be confirmed.":
            continue
        prefix = raw.split(":", 1)[0].strip() if ":" in raw else ""
        if _section_key_for_point(prefix, raw) == "creative_direction":
            continue
        cleaned = _strip_category_prefix(prefix, raw)
        if _is_meaningless_answer(cleaned):
            continue
        done_when = (item.get("done_when") or "").strip() or "To be confirmed"
        # Split multi-page deliverables into separate checklist rows
        page_rows = _split_pages_from_text(cleaned)
        is_confirmed_item = bool(prefix and _norm(prefix) in confirmed_cats)
        if page_rows:
            for pg in page_rows:
                add_deliverable(
                    pg,
                    "",
                    "Confirmed with client" if is_confirmed_item else "To be confirmed",
                    "Pending",
                    styles["status_ok"] if is_confirmed_item else styles["status_warn"],
                )
            continue
        title = prefix if (prefix and len(prefix) <= 45 and _norm(prefix) != "deliverables") else cleaned[:80]
        desc = cleaned if title == prefix else ""
        add_deliverable(
            title,
            desc,
            done_when,
            "Pending" if "to be confirmed" in done_when.lower() else "In Progress",
            styles["status_ok"] if is_confirmed_item else styles["status_warn"],
        )

    for p in points:
        cat_norm = _norm(p.category)
        if _section_key_for_point(p.category, p.value) != "features" and cat_norm not in ("deliverables", "pages", "features"):
            continue
        if cat_norm == "deliverables" and rows:
            continue
        cls = _classify_point(p, has_brief_links=has_brief_links)
        if cls == "na":
            continue
        client_confirmed = cls == "confirmed" and (
            p.quote_verified
            or (p.answer_source == models.Point.SOURCE_CLIENT and bool((p.answer or "").strip()) and not _is_meaningless_answer(p.answer))
        )
        val = (p.confirmed_value if client_confirmed else "")
        page_rows = _split_pages_from_text(val)
        if page_rows:
            for pg in page_rows:
                add_deliverable(
                    pg,
                    "",
                    "Confirmed with client" if client_confirmed else "To be confirmed",
                    "Pending",
                    styles["status_ok"] if client_confirmed else styles["status_warn"],
                )
        else:
            add_deliverable(
                p.category,
                val if (client_confirmed and val) else "To be confirmed",
                "Confirmed with client" if client_confirmed else "To be confirmed",
                "Pending",
                styles["status_ok"] if client_confirmed else styles["status_warn"],
            )

    if not rows:
        story.append(KeepTogether([heading, Paragraph("To be confirmed.", styles["empty"])]))
        return

    table = _styled_table(
        ["", "Deliverable & Description", "Definition of Done", "Status"],
        rows,
        [6.5 * mm, CONTENT_WIDTH * 0.45, CONTENT_WIDTH * 0.34, CONTENT_WIDTH * 0.21 - 6.5 * mm],
        styles,
    )
    story.append(KeepTogether([heading, table]))


def _collect_vague_rows(brief) -> list[dict]:
    """Combine saved Unclear vague-word Points with fallback list matches (no AI call)."""
    rows = []
    seen = set()
    for p in brief.points.all():
        if (
            p.status == models.Point.STATUS_UNCLEAR
            and p.quote_verified
            and (p.value or "").strip()
            and (p.value or "").strip().lower() == (p.quote or "").strip().lower()
            and (
                (p.category or "").strip() in rules.VAGUE_CATEGORIES
                or (p.category or "").strip().lower() == "visual style"
            )
        ):
            key = p.value.strip().lower()
            if key in seen:
                continue
            seen.add(key)
            q = next((qq.text for qq in p.questions.all() if qq.text), "")
            rows.append(
                {
                    "word": p.value.strip(),
                    "category": p.category,
                    "explanation": p.reason or "This word does not give a measurable requirement.",
                    "question": q or f'What specifically do you mean by "{p.value.strip()}"?',
                    "suggestion": "Ask the client to describe it with measurable terms.",
                }
            )
    for row in local.explain_vague_words(brief.original_request):
        key = row["word"].lower()
        if key in seen:
            continue
        seen.add(key)
        rows.append(row)
    return rows


def vague_words_entry(brief) -> dict | None:
    """For a basic (rule-only) brief, explain each vague word and the question to ask."""
    if getattr(brief, "analysis_source", models.Brief.ANALYSIS_AI) != models.Brief.ANALYSIS_BASIC:
        return None
    rows = _collect_vague_rows(brief)
    if not rows:
        items = [
            {
                "text": "No vague words from the fixed list were found in this request.",
                "done_when": "",
            }
        ]
    else:
        items = []
        for row in rows:
            items.append(
                {
                    "text": (
                        f'"{row["word"]}": {row["explanation"]} '
                        f'Question to ask: {row["question"]} '
                        f'Suggested answer: {row["suggestion"]}'
                    ),
                    "done_when": "",
                }
            )
    return {"key": "vague_words", "title": "Vague words explained", "items": items}


def _vague_words_block(brief, styles):
    """A short explanation of each vague word, only for a basic (rule-only) brief."""
    rows = _collect_vague_rows(brief)
    heading = Paragraph("Vague words explained", styles["h2"])
    if not rows:
        return KeepTogether(
            [
                heading,
                Paragraph("No vague words from the fixed list were found in this request.", styles["empty"]),
            ]
        )
    table_rows = [
        [
            Paragraph(f"<b>{escape(row['word'])}</b>", styles["body"]),
            Paragraph(_para_text(row["explanation"]), styles["small"]),
            Paragraph(_para_text(row["question"]), styles["small"]),
            Paragraph(_para_text(row["suggestion"]), styles["small"]),
        ]
        for row in rows
    ]
    table = _styled_table(
        ["Vague word", "What it can mean", "Question to ask the client", "Suggested answer"],
        table_rows,
        [CONTENT_WIDTH * 0.15, CONTENT_WIDTH * 0.30, CONTENT_WIDTH * 0.28, CONTENT_WIDTH * 0.27],
        styles,
    )
    return [heading, table]


def _build_story(brief, sections: list[dict], points: list, today: date):
    styles = _styles()
    has_links = brief.links.exists()
    has_ref_imgs = brief.ui_templates.filter(kind="image").exists()
    extra_features = _extract_request_features(brief.original_request, points)
    conflicts = _collect_all_conflicts(points, original_request=brief.original_request)
    outstanding_q = _build_outstanding_questions(brief, points, conflicts)
    metrics = _compute_metrics(brief, points, conflicts, outstanding_q, extra_features=extra_features)
    if metrics["remaining_open"] == 0:
        # Never show extra_features as Unclear or Missing when the brief has 0 of both.
        extra_features = [f for f in extra_features if f.get("status", "confirmed") == "confirmed"]
        outstanding_q = []
        metrics["outstanding_questions_count"] = 0
    sections_map = _section_lookup(sections)
    detected_category = _detect_category(brief, points)

    story = []

    # 1. Project Information (explicitly numbered section, full title, detected category, honest score)
    story.append(Paragraph("1. Project Information", styles["h2"]))
    story.append(Paragraph(_para_text(brief.title or "Untitled brief"), styles["title"]))
    meta_line = "  \u00b7  ".join([
        f"Category: {detected_category}",
        f"Status: {metrics['status_detail']}",
        f"Generated: {today:%d %B %Y}",
    ])
    story.append(Paragraph(escape(meta_line), styles["meta"]))
    story.append(_metrics_strip(metrics, styles))
    story.append(Spacer(1, 3))
    formula_text = (
        f"Confirmed completeness: {metrics['confirmed_count']} of {metrics['applicable']} applicable "
        f"requirements confirmed ({metrics['percent']}%), including {metrics['missing_count']} missing "
        f"item(s). Unclear requirements, meaningless answers, missing items, and unconfirmed proposals "
        f"never count toward confirmed completeness."
    )
    story.append(Paragraph(escape(formula_text), styles["small"]))
    if getattr(brief, "analysis_source", models.Brief.ANALYSIS_AI) == models.Brief.ANALYSIS_BASIC:
        story.append(Spacer(1, 3))
        story.append(
            Paragraph(
                escape(
                    "Basic analysis: AI was not available for this request. "
                    "Vague words, dates and amounts come from fixed rules only."
                ),
                styles["small"],
            )
        )
        block = _vague_words_block(brief, styles)
        if isinstance(block, list):
            story.extend(block)
        else:
            story.append(block)

    # 2. Original Client Request (verbatim)
    raw_req = brief.original_request or "No request text recorded."
    story.append(KeepTogether([
        Paragraph("2. Original Client Request (Verbatim)", styles["h2"]),
        _callout_box([Paragraph(_para_text(raw_req), styles["body"])], bg=SOFT_BG, border=LINE, accent=RED),
    ]))

    # 3. Project Overview & Objective
    overview_lines = []
    if (brief.overview or "").strip():
        overview_lines.append(Paragraph(f"<b>Project purpose:</b> {_para_text(brief.overview.strip())}", styles["body"]))
    obj_pts = [p for p in points if (p.category or "").lower() == "objective"]
    for p in obj_pts:
        cls = _classify_point(p)
        val = p.confirmed_value if cls == "confirmed" else (p.value or "To be confirmed")
        lbl = "Confirmed objective" if cls == "confirmed" else f"Objective ({cls.title()})"
        overview_lines.append(Paragraph(f"<b>{escape(lbl)}:</b> {_para_text(val)}", styles["body"]))
    aud_pts = [p for p in points if (p.category or "").lower() == "audience"]
    if aud_pts:
        p = aud_pts[0]
        val = p.confirmed_value if _is_truly_confirmed(p) else (p.value or "To be confirmed")
        overview_lines.append(Paragraph(f"<b>Target audience:</b> {_para_text(val)}", styles["body"]))
    else:
        overview_lines.append(Paragraph("<b>Target audience:</b> To be confirmed", styles["body"]))
    scope_items = _dedupe_lines([i.get("text", "") for i in _section_text_items(sections_map.get("scope"))])
    if scope_items:
        overview_lines.append(Paragraph(f"<b>Scope:</b> {_para_text('; '.join(scope_items))}", styles["body"]))
    if not overview_lines:
        overview_lines.append(Paragraph("To be confirmed.", styles["empty"]))
    story.append(KeepTogether([Paragraph("3. Project Overview &amp; Objective", styles["h2"])] + overview_lines))

    # 4. Requirements Analysis (includes extracted features + core missing items)
    req_rows = []
    for p in points:
        cls = _classify_point(p, has_brief_links=has_links, has_ref_images=has_ref_imgs)
        if cls == "na":
            continue
        desc = (p.confirmed_value if cls == "confirmed" else p.value) or "Not stated"
        if p.reason and cls != "confirmed":
            desc = f"{desc} ({p.reason})"
        st_label = {"confirmed": "Confirmed", "unclear": "Unclear", "missing": "Missing"}[cls]
        st_style = {"confirmed": styles["status_ok"], "unclear": styles["status_warn"], "missing": styles["status_miss"]}[cls]
        req_rows.append([
            Paragraph(f"<b>{escape(p.category)}</b>", styles["body"]),
            Paragraph(_para_text(desc), styles["small"]),
            Paragraph(escape(st_label), st_style),
            Paragraph(_para_text(_evidence_text(p, has_brief_links=has_links)), styles["small"]),
        ])
    for feat in extra_features:
        req_rows.append([
            Paragraph(f"<b>{escape(feat['category'])}</b>", styles["body"]),
            Paragraph(_para_text(feat["value"]), styles["small"]),
            Paragraph("Confirmed", styles["status_ok"]),
            Paragraph(_para_text(feat["evidence"]), styles["small"]),
        ])
    for label in metrics["core_missing_labels"]:
        req_rows.append([
            Paragraph(f"<b>{escape(label)}</b>", styles["body"]),
            Paragraph("Not provided", styles["small"]),
            Paragraph("Missing", styles["status_miss"]),
            Paragraph("Not provided in the original client request.", styles["small"]),
        ])
    heading4 = Paragraph("4. Requirements Analysis", styles["h2"])
    if req_rows:
        req_table = _styled_table(
            ["Requirement", "Description", "Status", "Source Evidence / Provenance"],
            req_rows,
            [CONTENT_WIDTH * 0.21, CONTENT_WIDTH * 0.30, CONTENT_WIDTH * 0.13, CONTENT_WIDTH * 0.36],
            styles,
        )
        story.append(KeepTogether([heading4, req_table]))
    else:
        story.append(KeepTogether([heading4, Paragraph("No requirements analysed yet.", styles["empty"])]))

    # 5. Clarification Answers & Attribution
    clar_rows = []
    for p in points:
        cls = _classify_point(p, has_brief_links=has_links, has_ref_images=has_ref_imgs)
        if p.answer_source == models.Point.SOURCE_CLIENT and (p.answer or "").strip():
            when = f"{p.answer_at:%d %b %Y}" if p.answer_at else "Date not recorded"
            meaningless = (
                not _is_selected_choice(p, p.answer)
                and not _is_not_decided(p.answer)
                and _is_meaningless_answer(p.answer)
            )
            detail = p.answer.strip() if meaningless else (briefgen.choice_title_and_desc(p) or p.answer.strip())
            status_text = "Rejected \u2014 Unclear" if meaningless else ("Client-confirmed" if cls == "confirmed" else "Needs review")
            status_style = styles["status_warn"] if (meaningless or cls != "confirmed") else styles["status_ok"]
            clar_rows.append([
                Paragraph(f"<b>{escape(p.category)}</b>", styles["body"]),
                Paragraph("Client", styles["status_ok"] if not meaningless else styles["status_warn"]),
                Paragraph(_para_text(detail), styles["small"]),
                Paragraph(escape(when), styles["small"]),
                Paragraph(status_text, status_style),
            ])
        for pr in (p.pending_proposals() if cls in ("unclear", "missing") else []):
            text = (pr.text or "").strip()
            if text:
                when = f"{pr.created_at:%d %b %Y}" if getattr(pr, "created_at", None) else "Date not recorded"
                clar_rows.append([
                    Paragraph(f"<b>{escape(p.category)}</b>", styles["body"]),
                    Paragraph("Freelancer", styles["status_warn"]),
                    Paragraph(_para_text(text), styles["small"]),
                    Paragraph(escape(when), styles["small"]),
                    Paragraph("Unconfirmed Proposal", styles["status_warn"]),
                ])
    heading5 = Paragraph("5. Clarification Answers &amp; Attribution", styles["h2"])
    if clar_rows:
        clar_table = _styled_table(
            ["Requirement", "Supplied By", "Answer / Proposal", "Date", "Status"],
            clar_rows,
            [CONTENT_WIDTH * 0.19, CONTENT_WIDTH * 0.12, CONTENT_WIDTH * 0.39, CONTENT_WIDTH * 0.13, CONTENT_WIDTH * 0.17],
            styles,
        )
        story.append(KeepTogether([heading5, clar_table]))
    else:
        story.append(KeepTogether([heading5, Paragraph("No clarification answers recorded yet.", styles["empty"])]))

    # Genuine conflicts callout (only shown for real client-vs-client contradictions)
    if conflicts:
        story.append(Spacer(1, 5))
        lines = [Paragraph("<b>Genuine Conflicts Requiring Client Decision</b>", styles["status_miss"])]
        for c in conflicts:
            lines.append(
                Paragraph(
                    escape(
                        f"\u2022 {c['category']}: \"{c['value_a']}\" ({c['source_a']}) vs. "
                        f"\"{c['value_b']}\" ({c['source_b']}). Decision needed: {c['decision']}"
                    ),
                    styles["small"],
                )
            )
        story.append(_callout_box(lines, bg=RED_BG, border=RED_BORDER, accent=RED))

    # 6. Deliverables Checklist (mandatory, deduplicated, pages as separate rows)
    _build_deliverables(story, sections_map, points, styles, extra_features=extra_features, has_brief_links=has_links)

    # 7. Creative Direction & Specifications (ONLY confirmed values; never unconfirmed or rejected!)
    buckets = {
        "creative_direction": [],
        "features": [],
        "specifications": [],
        "budget": [],
        "deadline": [],
        "revisions": [],
        "definition_of_done": [],
    }
    for feat in extra_features:
        buckets["features"].append(feat["category"])

    unconfirmed_texts = set()
    confirmed_cats_norm = set()
    for p in points:
        cls = _classify_point(p, has_brief_links=has_links, has_ref_images=has_ref_imgs)
        if cls == "na":
            continue
        if cls != "confirmed":
            for t in (p.value, p.answer):
                if t:
                    unconfirmed_texts.add(_norm(t))
            continue
        confirmed_cats_norm.add(_norm(p.category))
        # Route strictly by point.category (never re-split chosen descriptions into other rows).
        target = _section_key_for_point(p.category)
        if target not in buckets:
            continue
        if p.answer_source == models.Point.SOURCE_CLIENT and (p.answer or "").strip():
            val = briefgen.choice_title_and_desc(p)
        else:
            val = p.confirmed_value
        if val and (_is_selected_choice(p, p.answer) or _is_not_decided(val) or not _is_meaningless_answer(val)):
            buckets[target].append(_strip_category_prefix(p.category, val))

    # Only carry editor section items through if they are NOT unconfirmed/rejected values
    section_to_bucket = {
        "creative_direction": "creative_direction",
        "visual_style": "creative_direction",
        "style": "creative_direction",
        "features": "features",
        "pages": "features",
        "scope": "features",
        "deliverables": "features",
        "specifications": "specifications",
        "budget": "budget",
        "deadline": "deadline",
        "timeline": "deadline",
        "revisions": "revisions",
        "definition_of_done": "definition_of_done",
        "acceptance": "definition_of_done",
    }
    for sk, target in section_to_bucket.items():
        for item in _section_text_items(sections_map.get(sk)):
            raw = (item.get("text") or "").strip()
            if not raw or raw.lower() == "to be confirmed.":
                continue
            prefix = raw.split(":", 1)[0].strip() if ":" in raw else ""
            cleaned = _strip_category_prefix(prefix, raw)
            if not cleaned or _is_meaningless_answer(cleaned):
                continue
            if _norm(cleaned) in unconfirmed_texts:
                continue
            # If the prefix matches a point category that is NOT confirmed, skip it
            if prefix and any(_norm(p.category) == _norm(prefix) and _classify_point(p, has_brief_links=has_links) != "confirmed" for p in points):
                continue
            re_target = _section_key_for_point(prefix, raw) if prefix else target
            final_target = re_target if re_target in buckets else target
            buckets[final_target].append(cleaned)

    spec_defs = [
        ("Design Preferences / Visual Style", "creative_direction"),
        ("Functional Requirements", "features"),
        ("Technical Specifications", "specifications"),
        ("Budget", "budget"),
        ("Deadline", "deadline"),
        ("Revision Terms", "revisions"),
        ("Definition of done", "definition_of_done"),
    ]
    spec_rows = []
    for label, bucket_key in spec_defs:
        deduped = _dedupe_values(buckets[bucket_key], category=label)
        spec_rows.append([
            Paragraph(f"<b>{escape(label)}</b>", styles["body"]),
            Paragraph(_para_text(" \u00b7 ".join(deduped)) if deduped else "To be confirmed", styles["body"] if deduped else styles["empty"]),
        ])

    # Deduplicated reference links, uploaded reference images, or explicit "No references"
    ref_seen = set()
    ref_lines = []
    for link in brief.links.all():
        url = (link.url or "").strip()
        key = _norm_url(url)
        if url and key not in ref_seen:
            ref_seen.add(key)
            note = (link.note or "").strip()
            ref_lines.append(f"{url} \u2014 {note}" if note else url)
    for tmpl in brief.ui_templates.filter(kind="image"):
        ref_lines.append(f"Uploaded reference image: {tmpl.filename}")
    if not ref_lines:
        for p in points:
            if _is_reference_category(p.category) and p.answer_source == models.Point.SOURCE_CLIENT and _is_not_decided(p.answer):
                ref_lines.append(p.answer.strip())
                break
    spec_rows.append([
        Paragraph("<b>References &amp; URLs</b>", styles["body"]),
        Paragraph(_para_text("\n".join(ref_lines)) if ref_lines else "To be confirmed", styles["small"] if ref_lines else styles["empty"]),
    ])

    heading7 = Paragraph("7. Creative Direction &amp; Specifications", styles["h2"])
    spec_table = _styled_table(
        ["Area", "Details"],
        spec_rows,
        [CONTENT_WIDTH * 0.28, CONTENT_WIDTH * 0.72],
        styles,
    )
    style_image_block = _selected_style_image_block(brief, points, styles, has_brief_links=has_links)
    story.append(KeepTogether([heading7, spec_table]))
    if style_image_block:
        story.append(Spacer(1, 5))
        story.append(KeepTogether(style_image_block))

    # Embedded UI template images / video cards
    templates = list(brief.ui_templates.all())
    if templates:
        story.append(Spacer(1, 5))
        for item in templates:
            name = item.filename or "Template"
            caption = (item.caption or "").strip()
            if item.kind == "image":
                flowable = None
                try:
                    flowable = _image_flowable(item.file.path, CONTENT_WIDTH, 80 * mm)
                except Exception:  # noqa: BLE001
                    flowable = None
                if flowable is not None:
                    block = [flowable]
                    if caption:
                        block.append(Paragraph(_para_text(caption), styles["small"]))
                    block.append(Paragraph(escape(name), styles["small"]))
                    story.append(KeepTogether(block))
            else:
                story.append(_video_box(name, caption, styles))
            story.append(Spacer(1, 4))

    # 8. Prioritised Outstanding Questions
    heading8 = Paragraph("8. Prioritised Outstanding Questions", styles["h2"])
    if outstanding_q:
        q_rows = [
            [
                Paragraph(escape(q["priority"]), styles["body_bold"]),
                Paragraph(escape(q["category"]), styles["body"]),
                Paragraph(escape(q["status"]), styles["status_miss"] if q["status"] in ("Conflict", "Missing") else styles["status_warn"]),
                Paragraph(_para_text(q["question"]), styles["body"]),
            ]
            for q in outstanding_q
        ]
        q_table = _styled_table(
            ["Priority", "Requirement", "Status", "Question for the Client"],
            q_rows,
            [CONTENT_WIDTH * 0.10, CONTENT_WIDTH * 0.21, CONTENT_WIDTH * 0.13, CONTENT_WIDTH * 0.56],
            styles,
        )
        story.append(KeepTogether([heading8, q_table]))
    else:
        story.append(KeepTogether([heading8, Paragraph("All required decisions are confirmed.", styles["empty"])]))

    # 9. Unconfirmed Proposals (always labelled Unconfirmed Proposal, never Confirmed)
    pending = metrics["pending_proposals"]
    if pending:
        heading9 = Paragraph("9. Unconfirmed Freelancer Proposals", styles["h2"])
        notice = _callout_box(
            [Paragraph("<b>Not client-confirmed:</b> These freelancer suggestions are pending approval and do not count toward confirmed completeness.", styles["status_warn"])],
            bg=AMBER_BG,
            border=AMBER_BORDER,
            accent=AMBER,
            pad_v=5,
        )
        p_rows = [
            [
                Paragraph(f"<b>{escape(p.category)}</b>", styles["body"]),
                Paragraph("Unconfirmed Proposal", styles["status_warn"]),
                Paragraph(_para_text(pr.text.strip()), styles["small"]),
            ]
            for p, pr in pending
        ]
        p_table = _styled_table(
            ["Requirement", "Label", "Proposed Interpretation / Suggestion"],
            p_rows,
            [CONTENT_WIDTH * 0.22, CONTENT_WIDTH * 0.22, CONTENT_WIDTH * 0.56],
            styles,
        )
        story.append(KeepTogether([heading9, notice, Spacer(1, 3), p_table]))

    return story, metrics


# --- Public API (preserved signatures) ---------------------------------------
def _sections_for_export(brief, payload) -> list[dict]:
    if isinstance(payload, list) and payload:
        result = []
        for entry in payload:
            if not isinstance(entry, dict):
                continue
            items = []
            for item in entry.get("items") or []:
                if not isinstance(item, dict):
                    continue
                items.append({
                    "text": str(item.get("text") or "")[:4000],
                    "done_when": str(item.get("done_when") or "")[:500],
                })
            result.append({
                "key": str(entry.get("key") or "")[:60],
                "title": str(entry.get("title") or "")[:120],
                "items": items,
            })
        if result:
            return result
    return [
        {"key": section.key, "title": section.title, "items": section.items}
        for section in brief.sections.all()
    ]


def clean_filename(title: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9]+", "-", (title or "").strip()).strip("-").lower()
    cleaned = cleaned[:60].strip("-")
    return f"{cleaned or 'briefready-brief'}.pdf"


def _clarifications_entry(brief) -> dict | None:
    """Live list of client answers, suggestions and deduplicated links."""
    items = []
    points = list(brief.points.prefetch_related("proposals").order_by("order", "id"))
    for point in points:
        category = (point.category or "").strip() or "Point"
        if (
            point.status == models.Point.STATUS_CONFIRMED
            and point.answer_source == models.Point.SOURCE_CLIENT
            and (point.answer or "").strip()
        ):
            detail = briefgen._choice_detail(point) or point.answer
            items.append({"text": f"{category}: {detail}", "done_when": ""})
            continue
        if not point.is_open:
            continue
        for proposal in point.pending_proposals():
            text = (proposal.text or "").strip()
            if text:
                items.append({"text": f"{category}: {text} (Unconfirmed Proposal)", "done_when": ""})
    seen_urls = set()
    for link in brief.links.all():
        url = (link.url or "").strip()
        key = _norm_url(url)
        if not url or key in seen_urls:
            continue
        seen_urls.add(key)
        note = (link.note or "").strip()
        text = f"Reference link: {url} \u2014 {note}" if note else f"Reference link: {url}"
        items.append({"text": text, "done_when": ""})
    if not items:
        return None
    return {"key": "clarifications", "title": "Added from clarification", "items": items}


def render_brief_pdf(brief, sections_payload=None, score=None) -> tuple[bytes, str]:
    """Return (pdf bytes, filename). Computes honest metrics from persisted brief state."""
    _register_fonts()
    points = list(brief.points.prefetch_related("proposals").order_by("order", "id"))
    sections = _sections_for_export(brief, sections_payload)
    today = date.today()
    title = brief.title or "Untitled brief"
    story, metrics = _build_story(brief, sections, points, today)
    buffer = io.BytesIO()

    doc = BaseDocTemplate(
        buffer,
        pagesize=A4,
        leftMargin=MARGIN_X,
        rightMargin=MARGIN_X,
        topMargin=28 * mm,
        bottomMargin=19 * mm,
        title=title,
        author="BriefReady",
        subject="Project brief",
    )
    frame = Frame(
        doc.leftMargin,
        doc.bottomMargin,
        doc.width,
        doc.height,
        id="main",
        leftPadding=0,
        rightPadding=0,
        topPadding=0,
        bottomPadding=0,
    )

    def on_page(canvas_obj, _doc):
        _draw_header(canvas_obj, title, _doc.page == 1, status_label=metrics["status_label"])

    doc.addPageTemplates([PageTemplate(id="page", frames=[frame], onPage=on_page)])
    doc.build(story, canvasmaker=partial(NumberedCanvas, footer_title=title))
    return buffer.getvalue(), clean_filename(title)
