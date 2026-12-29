"""PDF export with ReportLab. A4, embedded font with the rupee sign, page numbers."""
import io
import re
from datetime import date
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
    PageTemplate,
    Paragraph,
    Spacer,
    Table,
    TableStyle,
)

from briefs import models
from briefs.services import briefgen, local

FONT_DIR = settings.BASE_DIR / "static" / "fonts"
FONT_REGULAR = "PlusJakartaSans-Medium"
FONT_SEMIBOLD = "PlusJakartaSans-SemiBold"
FONT_BOLD = "PlusJakartaSans-Bold"

INK = colors.HexColor("#171717")
MUTED = colors.HexColor("#66666B")
RED = colors.HexColor("#DC2626")
LINE = colors.HexColor("#E4E4E7")

_fonts_registered = False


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


def _draw_header(c, title: str, first: bool):
    width, height = A4
    left = 18 * mm
    top = height - 14 * mm
    _draw_mark(c, left, top - 2, 0.5)
    _draw_wordmark(c, left + 29, top + 2, 14)
    c.setFont(FONT_REGULAR, 8.5)
    c.setFillColor(MUTED)
    c.drawRightString(width - 18 * mm, top + 4, "Project brief" if first else _short(title, 60))
    c.setStrokeColor(LINE)
    c.setLineWidth(0.7)
    c.line(left, top - 10, width - 18 * mm, top - 10)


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
        self.setLineWidth(0.6)
        self.line(18 * mm, 15 * mm, width - 18 * mm, 15 * mm)
        self.setFont(FONT_REGULAR, 8)
        self.setFillColor(MUTED)
        self.drawString(18 * mm, 10.5 * mm, "BriefReady  \u00b7  " + _short(self._footer_title, 55))
        self.drawRightString(width - 18 * mm, 10.5 * mm, f"Page {self._pageNumber} of {count}")
        self.restoreState()


# --- Content -----------------------------------------------------------------
def _styles():
    body = ParagraphStyle(
        "body", fontName=FONT_REGULAR, fontSize=9.8, leading=14.4, textColor=INK, spaceAfter=3
    )
    return {
        "title": ParagraphStyle(
            "title", fontName=FONT_BOLD, fontSize=20, leading=25, textColor=INK, spaceAfter=4
        ),
        "meta": ParagraphStyle(
            "meta", fontName=FONT_REGULAR, fontSize=9, leading=13, textColor=MUTED, spaceAfter=8
        ),
        "h2": ParagraphStyle(
            "h2", fontName=FONT_BOLD, fontSize=12, leading=15, textColor=INK, spaceBefore=13, spaceAfter=5
        ),
        "h2_first": ParagraphStyle(
            "h2_first", fontName=FONT_BOLD, fontSize=12, leading=15, textColor=INK, spaceBefore=2, spaceAfter=5
        ),
        "body": body,
        "bullet": ParagraphStyle(
            "bullet",
            parent=body,
            leftIndent=13,
            bulletIndent=1,
            bulletFontName=FONT_SEMIBOLD,
            bulletFontSize=9.8,
        ),
        "small": ParagraphStyle(
            "small", fontName=FONT_REGULAR, fontSize=8.4, leading=11.5, textColor=MUTED, spaceBefore=1.5
        ),
        "empty": ParagraphStyle(
            "empty", fontName=FONT_REGULAR, fontSize=9.6, leading=13, textColor=MUTED
        ),
    }


def _para_text(text: str) -> str:
    return escape(str(text or "")).replace("\r\n", "\n").replace("\n", "<br/>")


def _checklist_row(item: dict, style_body, style_small):
    content_width = A4[0] - 36 * mm
    box = Table([[""]], colWidths=[3.8 * mm], rowHeights=[3.8 * mm])
    box.setStyle(
        TableStyle(
            [
                ("BOX", (0, 0), (-1, -1), 0.8, INK),
                ("BACKGROUND", (0, 0), (-1, -1), colors.white),
            ]
        )
    )
    text = (item.get("text") or "").strip()
    done_when = (item.get("done_when") or "").strip() or "To be confirmed"
    cell = []
    if text:
        cell.append(Paragraph(_para_text(text), style_body))
    cell.append(Paragraph(escape(f"Done when: {done_when}"), style_small))
    row = Table([[box, cell]], colWidths=[6.5 * mm, content_width - 6.5 * mm])
    row.setStyle(
        TableStyle(
            [
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LEFTPADDING", (0, 0), (-1, -1), 0),
                ("RIGHTPADDING", (0, 0), (-1, -1), 0),
                ("TOPPADDING", (0, 0), (-1, -1), 0),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 0),
                ("LEFTPADDING", (1, 0), (1, 0), 3),
                ("TOPPADDING", (0, 0), (0, 0), 1.2),
            ]
        )
    )
    return row


def _image_flowable(path: str, max_width: float, max_height: float):
    """Return a scaled ReportLab image, or None when the file cannot be read."""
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
    except Exception:  # noqa: BLE001 - bad or unsupported image data
        return None


def _video_box(name: str, caption: str, styles):
    """Videos cannot play inside a PDF, so show a clear labelled card."""
    content_width = A4[0] - 36 * mm
    lines = [Paragraph(escape(f"Video template: {name}"), styles["body"])]
    if caption:
        lines.append(Paragraph(escape(caption), styles["small"]))
    lines.append(Paragraph("Open this brief in BriefReady to play the video.", styles["small"]))
    box = Table([[lines]], colWidths=[content_width])
    box.setStyle(
        TableStyle(
            [
                ("BOX", (0, 0), (-1, -1), 0.8, LINE),
                ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#F4F4F5")),
                ("LEFTPADDING", (0, 0), (-1, -1), 10),
                ("RIGHTPADDING", (0, 0), (-1, -1), 10),
                ("TOPPADDING", (0, 0), (-1, -1), 9),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 9),
            ]
        )
    )
    return box


def _build_story(brief, sections: list[dict], today: date):
    styles = _styles()
    story = [Paragraph(_para_text(brief.title or "Untitled brief"), styles["title"])]
    meta = "  \u00b7  ".join(
        [brief.project_type or "Project", f"Status: {brief.state_label}", f"Date: {today:%d %B %Y}"]
    )
    story.append(Paragraph(escape(meta), styles["meta"]))
    if getattr(brief, "analysis_source", "") == models.Brief.ANALYSIS_BASIC:
        story.append(
            Paragraph(
                escape(
                    "Basic analysis: AI was not available for this request. "
                    "Vague words, dates and amounts come from fixed rules only."
                ),
                styles["small"],
            )
        )

    first = True
    for entry in sections:
        title = str(entry.get("title") or "").strip() or "Section"
        key = str(entry.get("key") or "")
        items = [
            item
            for item in (entry.get("items") or [])
            if (item.get("text") or "").strip() or (item.get("done_when") or "").strip()
        ]
        story.append(Paragraph(_para_text(title), styles["h2_first" if first else "h2"]))
        first = False

        if key == "ui_templates":
            templates = list(brief.ui_templates.all())
            if not templates:
                story.append(Paragraph("To be confirmed.", styles["empty"]))
                continue
            content_width = A4[0] - 36 * mm
            for item in templates:
                name = item.filename or "Template"
                caption = (item.caption or "").strip()
                if item.kind == "image":
                    flowable = None
                    try:
                        flowable = _image_flowable(item.file.path, content_width, 95 * mm)
                    except Exception:  # noqa: BLE001 - missing file on disk
                        flowable = None
                    if flowable is not None:
                        story.append(flowable)
                        if caption:
                            story.append(Spacer(1, 2))
                            story.append(Paragraph(_para_text(caption), styles["small"]))
                        story.append(Paragraph(escape(name), styles["small"]))
                    else:
                        story.append(
                            Paragraph(escape(f"Image template could not be added: {name}"), styles["small"])
                        )
                else:
                    story.append(_video_box(name, caption, styles))
                story.append(Spacer(1, 8))
            continue

        if not items:
            story.append(Paragraph("To be confirmed.", styles["empty"]))
            continue

        if key == "deliverables":
            for item in items:
                story.append(_checklist_row(item, styles["body"], styles["small"]))
                story.append(Spacer(1, 3))
        elif key == "outstanding_questions":
            for number, item in enumerate(items, start=1):
                text = item.get("text") or ""
                story.append(Paragraph(_para_text(text), styles["bullet"], bulletText=f"{number}."))
                story.append(Spacer(1, 1.5))
        elif len(items) == 1:
            story.append(Paragraph(_para_text(items[0].get("text") or ""), styles["body"]))
        else:
            for item in items:
                story.append(
                    Paragraph(_para_text(item.get("text") or ""), styles["bullet"], bulletText="\u2022")
                )
                story.append(Spacer(1, 1.5))
    return story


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
                items.append(
                    {
                        "text": str(item.get("text") or "")[:4000],
                        "done_when": str(item.get("done_when") or "")[:500],
                    }
                )
            result.append(
                {
                    "key": str(entry.get("key") or "")[:60],
                    "title": str(entry.get("title") or "")[:120],
                    "items": items,
                }
            )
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
    """Live list of client answers, suggestions and links. Never stale after edits."""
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
        state = "Unclear" if point.status == models.Point.STATUS_UNCLEAR else "Missing"
        for proposal in point.pending_proposals():
            text = (proposal.text or "").strip()
            if text:
                items.append(
                    {"text": f"{category}: {text} (suggestion, still {state})", "done_when": ""}
                )
    for link in brief.links.all():
        url = (link.url or "").strip()
        if not url:
            continue
        note = (link.note or "").strip()
        text = f"Reference link: {url} \u2014 {note}" if note else f"Reference link: {url}"
        items.append({"text": text, "done_when": ""})
    if not items:
        return None
    return {"key": "clarifications", "title": "Added from clarification", "items": items}


def _live_entries(brief) -> list[dict]:
    entries = []
    clarification = _clarifications_entry(brief)
    if clarification:
        entries.append(clarification)
    entries.append({"key": "ui_templates", "title": "Templates for UI", "items": []})
    return entries


def _with_live_sections(brief, sections: list[dict]) -> list[dict]:
    """Always add fresh clarification and UI template sections after References."""
    live = _live_entries(brief)
    sections = [
        section
        for section in sections
        if str(section.get("key") or "") not in {"clarifications", "ui_templates"}
    ]
    keys = [str(section.get("key") or "") for section in sections]
    position = keys.index("references") + 1 if "references" in keys else len(sections)
    return sections[:position] + live + sections[position:]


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


def render_brief_pdf(brief, sections_payload=None, score=None) -> tuple[bytes, str]:
    """Return (pdf bytes, filename). Uses the editor's current content when given."""
    _register_fonts()
    sections = _with_live_sections(brief, _sections_for_export(brief, sections_payload))
    vague_entry = vague_words_entry(brief)
    if vague_entry:
        sections = [vague_entry] + sections
    today = date.today()
    title = brief.title or "Untitled brief"
    buffer = io.BytesIO()

    doc = BaseDocTemplate(
        buffer,
        pagesize=A4,
        leftMargin=18 * mm,
        rightMargin=18 * mm,
        topMargin=31 * mm,
        bottomMargin=20 * mm,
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
        _draw_header(canvas_obj, title, _doc.page == 1)

    doc.addPageTemplates([PageTemplate(id="page", frames=[frame], onPage=on_page)])
    story = _build_story(brief, sections, today)
    if score and score.get("percent") is not None:
        story.insert(
            2,
            Paragraph(
                escape(f"Requirements completeness: {score['percent']}% ({score['band']})"),
                _styles()["meta"],
            ),
        )
    doc.build(story, canvasmaker=partial(NumberedCanvas, footer_title=title))
    return buffer.getvalue(), clean_filename(title)
