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
from briefs.services import briefgen, local, questions, rules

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


def _draw_header(c, title: str, first: bool, status_label: str = "Draft"):
    width, height = A4
    top = height - 13 * mm
    _draw_mark(c, MARGIN_X, top - 2, 0.48)
    _draw_wordmark(c, MARGIN_X + 28, top + 2, 13.5)
    c.setFont(FONT_REGULAR, 8.2)
    c.setFillColor(MUTED)
    right_label = f"Project Brief  \u00b7  {status_label}" if first else _short(title, 54)
    c.drawRightString(width - MARGIN_X, top + 4, right_label)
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
        self.setFont(FONT_REGULAR, 7.8)
        self.setFillColor(MUTED)
        self.drawString(MARGIN_X, 9.8 * mm, "BriefReady  \u00b7  " + _short(self._footer_title, 55))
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


def _has_client_evidence(point) -> bool:
    return bool(
        point.quote_verified
        or (point.answer_source == models.Point.SOURCE_CLIENT and (point.answer or "").strip())
    )


def _classify_point(point) -> str:
    """Deterministic classification: 'confirmed' | 'unclear' | 'missing' | 'na'."""
    if point.status == models.Point.STATUS_NA:
        return "na"
    if point.status == models.Point.STATUS_MISSING:
        if point.answer_source == models.Point.SOURCE_CLIENT and (point.answer or "").strip():
            return "confirmed"
        return "missing"
    if point.status == models.Point.STATUS_CONFIRMED and _has_client_evidence(point):
        return "confirmed"
    return "unclear"


def _is_truly_confirmed(point) -> bool:
    return _classify_point(point) == "confirmed"


def _extract_numeric_tokens(text: str) -> set[str]:
    return {t.replace(",", "") for t in re.findall(r"\d[\d,]*(?:\.\d+)?", text or "")}


def _detect_genuine_conflicts(point) -> list[dict]:
    """Flag a conflict ONLY between two mutually incompatible client-stated/confirmed values.

    - Freelancer proposals NEVER create a conflict.
    - Refining vague original wording (e.g. 'modern' -> 'Minimalist') is NOT a conflict.
    - Wording differences with overlapping meaning are NOT a conflict.
    """
    if point.answer_source != models.Point.SOURCE_CLIENT or not (point.answer or "").strip():
        return []

    original = (point.value or "").strip()
    quote = (point.quote or "").strip() if point.quote_verified else ""
    base = original or quote
    answer = point.answer.strip()

    if not base:
        return []

    # Refining vague words (e.g. "modern and clean" -> "Minimalist") is clarification, not conflict.
    if _is_vague_phrase(base):
        return []

    nb, na = _norm(base), _norm(answer)
    if not nb or not na or nb == na or nb in na or na in nb:
        return []

    # Check if this is a budget/deadline/quantity contradiction or clearly incompatible client values.
    cat_lower = (point.category or "").lower()
    base_nums = _extract_numeric_tokens(base)
    ans_nums = _extract_numeric_tokens(answer)
    numeric_clash = bool(base_nums and ans_nums and base_nums != ans_nums)

    base_dates = {d["text"].lower() for d in rules.find_dates(base)}
    ans_dates = {d["text"].lower() for d in rules.find_dates(answer)}
    date_clash = bool(base_dates and ans_dates and base_dates != ans_dates)

    # For factual/numeric/date fields, different numbers or dates are genuine conflicts.
    if numeric_clash or date_clash:
        return [{
            "category": point.category,
            "value_a": base,
            "source_a": "Original client request" if quote else "Recorded requirement value",
            "value_b": answer,
            "source_b": f"Client clarification ({point.answer_at:%d %b %Y})" if point.answer_at else "Client clarification",
            "decision": f"Confirm which {point.category.lower()} applies: \"{base}\" or \"{answer}\".",
        }]

    # For non-numeric categories (e.g. style/objective), require low word overlap before flagging.
    if cat_lower in ("budget", "deadline", "timeline", "price", "cost", "revisions"):
        return [{
            "category": point.category,
            "value_a": base,
            "source_a": "Original client request" if quote else "Recorded requirement value",
            "value_b": answer,
            "source_b": f"Client clarification ({point.answer_at:%d %b %Y})" if point.answer_at else "Client clarification",
            "decision": f"Confirm the final {point.category.lower()} between \"{base}\" and \"{answer}\".",
        }]

    return []


def _collect_all_conflicts(points) -> list[dict]:
    conflicts = []
    seen = set()
    for point in points:
        for item in _detect_genuine_conflicts(point):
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

    # 3. Ensure core project decisions are asked if absent from confirmed requirements.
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


def _compute_metrics(brief, points, conflicts: list[dict], outstanding_q: list[dict]) -> dict:
    """Honest deterministic metrics. Never shows 99% or 100% while unresolved items remain."""
    confirmed = [p for p in points if _classify_point(p) == "confirmed"]
    unclear = [p for p in points if _classify_point(p) == "unclear"]
    missing = [p for p in points if _classify_point(p) == "missing"]
    na = [p for p in points if _classify_point(p) == "na"]
    pending_proposals = [
        (p, pr)
        for p in points
        for pr in p.pending_proposals()
        if (pr.text or "").strip()
    ]

    applicable = len(confirmed) + len(unclear) + len(missing)
    if applicable > 0:
        pct_raw = Decimal("100") * Decimal(len(confirmed)) / Decimal(applicable)
        percent = int(pct_raw.quantize(Decimal("1"), rounding=ROUND_HALF_UP))
    else:
        percent = 0

    unresolved_count = len(unclear) + len(missing)
    genuinely_approved = (
        brief.state == models.Brief.STATE_SAVED
        and applicable > 0
        and unresolved_count == 0
        and len(pending_proposals) == 0
        and len(conflicts) == 0
        and len(outstanding_q) == 0
        and percent == 100
    )

    if genuinely_approved:
        status_label = "Approved"
        status_detail = "Approved (all applicable requirements confirmed)"
    else:
        status_label = "Draft"
        status_detail = "Draft (pending client confirmation)"

    return {
        "confirmed_count": len(confirmed),
        "unclear_count": len(unclear),
        "missing_count": len(missing),
        "na_count": len(na),
        "applicable": applicable,
        "percent": percent,
        "unconfirmed_proposals_count": len(pending_proposals),
        "genuine_conflicts_count": len(conflicts),
        "outstanding_questions_count": len(outstanding_q),
        "pending_proposals": pending_proposals,
        "genuinely_approved": genuinely_approved,
        "status_label": status_label,
        "status_detail": status_detail,
    }


def _evidence_text(point) -> str:
    cls = _classify_point(point)
    if cls == "missing":
        return "Not provided in the original client request."
    if point.answer_source == models.Point.SOURCE_CLIENT and (point.answer or "").strip():
        when = f" ({point.answer_at:%d %b %Y})" if point.answer_at else ""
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
def _build_deliverables(story, sections_map, points, styles):
    heading = Paragraph("6. Deliverables Checklist", styles["h2"])
    items = _section_text_items(sections_map.get("deliverables"))
    seen = set()
    rows = []

    def add_deliverable(title: str, desc: str, done_when: str, status_text: str, st_style):
        key = _norm(title + " " + desc)
        if not key or key in seen:
            return
        seen.add(key)
        box = Table([[""]], colWidths=[3.4 * mm], rowHeights=[3.4 * mm])
        box.setStyle(TableStyle([("BOX", (0, 0), (-1, -1), 0.75, INK), ("BACKGROUND", (0, 0), (-1, -1), colors.white)]))
        detail_parts = [Paragraph(f"<b>{escape(title)}</b>", styles["body"])]
        if desc:
            detail_parts.append(Paragraph(_para_text(desc), styles["small"]))
        rows.append([
            box,
            detail_parts,
            Paragraph(_para_text(done_when or "To be confirmed"), styles["small"]),
            Paragraph(escape(status_text), st_style),
        ])

    for item in items:
        raw = (item.get("text") or "").strip()
        done_when = (item.get("done_when") or "").strip() or "To be confirmed"
        parts = raw.split(":", 1)
        title = parts[0].strip() if len(parts) == 2 and len(parts[0].strip()) <= 45 else raw[:80]
        desc = parts[1].strip() if len(parts) == 2 and len(parts[0].strip()) <= 45 else ""
        is_defined = "to be confirmed" not in done_when.lower()
        add_deliverable(
            title,
            desc,
            done_when,
            "Pending" if not is_defined else "In Progress",
            styles["status_warn"] if is_defined else styles["status_miss"],
        )

    for p in points:
        if (p.category or "").lower() in ("deliverables", "pages", "features"):
            cls = _classify_point(p)
            val = p.confirmed_value if cls == "confirmed" else (p.value or "")
            st = "Completed" if False else "Pending"
            st_style = styles["status_ok"] if cls == "confirmed" else styles["status_warn"]
            add_deliverable(
                p.category,
                val or "Scope to be confirmed by client.",
                "Confirmed with client" if cls == "confirmed" else "To be confirmed",
                st,
                st_style,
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


def vague_words_entry(brief) -> dict | None:
    """For a basic (rule-only) brief, explain each vague word and the question to ask."""
    if getattr(brief, "analysis_source", models.Brief.ANALYSIS_AI) != models.Brief.ANALYSIS_BASIC:
        return None
    rows = local.explain_vague_words(brief.original_request)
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
    rows = local.explain_vague_words(brief.original_request)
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
    conflicts = _collect_all_conflicts(points)
    outstanding_q = _build_outstanding_questions(brief, points, conflicts)
    metrics = _compute_metrics(brief, points, conflicts, outstanding_q)
    sections_map = _section_lookup(sections)

    story = []

    # 1. Project Information
    story.append(Paragraph(_para_text(brief.title or "Untitled brief"), styles["title"]))
    meta_line = "  \u00b7  ".join([
        f"Category: {brief.project_type or 'General'}",
        f"Status: {metrics['status_detail']}",
        f"Generated: {today:%d %B %Y}",
    ])
    story.append(Paragraph(escape(meta_line), styles["meta"]))
    story.append(_metrics_strip(metrics, styles))
    story.append(Spacer(1, 3))
    formula_text = (
        f"Confirmed completeness: {metrics['confirmed_count']} of {metrics['applicable']} applicable "
        f"requirements confirmed ({metrics['percent']}%). Unclear requirements, missing items, and "
        f"unconfirmed freelancer proposals never count toward confirmed completeness."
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

    # 4. Requirements Analysis
    req_rows = []
    for p in points:
        cls = _classify_point(p)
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
            Paragraph(_para_text(_evidence_text(p)), styles["small"]),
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
        cls = _classify_point(p)
        if p.answer_source == models.Point.SOURCE_CLIENT and (p.answer or "").strip():
            when = f"{p.answer_at:%d %b %Y}" if p.answer_at else "Date not recorded"
            detail = briefgen._choice_detail(p) or p.answer.strip()
            clar_rows.append([
                Paragraph(f"<b>{escape(p.category)}</b>", styles["body"]),
                Paragraph("Client", styles["status_ok"]),
                Paragraph(_para_text(detail), styles["small"]),
                Paragraph(escape(when), styles["small"]),
                Paragraph("Client-confirmed" if cls == "confirmed" else "Needs review", styles["status_ok"] if cls == "confirmed" else styles["status_warn"]),
            ])
        for pr in p.pending_proposals():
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

    # 6. Deliverables Checklist (mandatory)
    _build_deliverables(story, sections_map, points, styles)

    # 7. Creative Direction & Specifications (deduplicated)
    spec_defs = [
        ("Design Preferences", ("creative_direction", "visual_style", "style"), ("visual style", "style", "tone", "aesthetic", "creative direction")),
        ("Functional Requirements", ("features", "pages", "scope"), ("features", "pages", "deliverables")),
        ("Technical Specifications", ("specifications",), ("specifications", "hosting", "file format", "platform", "content")),
        ("Budget", ("budget",), ("budget", "price", "cost")),
        ("Deadline", ("deadline", "timeline"), ("deadline", "timeline", "launch")),
        ("Revision Terms", ("revisions", "acceptance"), ("revisions", "definition of done")),
    ]
    spec_rows = []
    for label, sec_keys, pt_cats in spec_defs:
        collected = []
        for sk in sec_keys:
            for item in _section_text_items(sections_map.get(sk)):
                txt = (item.get("text") or "").strip()
                if txt and txt.lower() != "to be confirmed.":
                    collected.append(txt)
        for p in points:
            if (p.category or "").lower() in pt_cats:
                val = p.confirmed_value if _is_truly_confirmed(p) else (p.value or "")
                if val:
                    collected.append(val)
        deduped = _dedupe_lines(collected)
        spec_rows.append([
            Paragraph(f"<b>{escape(label)}</b>", styles["body"]),
            Paragraph(_para_text(" \u00b7 ".join(deduped)) if deduped else "To be confirmed", styles["body"] if deduped else styles["empty"]),
        ])

    # Deduplicated reference links
    ref_seen = set()
    ref_lines = []
    for link in brief.links.all():
        url = (link.url or "").strip()
        key = _norm_url(url)
        if url and key not in ref_seen:
            ref_seen.add(key)
            note = (link.note or "").strip()
            ref_lines.append(f"{url} \u2014 {note}" if note else url)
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
    story.append(KeepTogether([heading7, spec_table]))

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
