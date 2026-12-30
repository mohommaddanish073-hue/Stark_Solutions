"""Brief section generation. Sections the user has not edited follow the review."""
from briefs import models
from briefs.services import questions

SECTION_DEFS = [
    ("overview", "Overview"),
    ("objective", "Objective"),
    ("audience", "Audience"),
    ("deliverables", "Deliverables"),
    ("creative_direction", "Creative direction"),
    ("specifications", "Specifications"),
    ("references", "References"),
    ("deadline", "Deadline"),
    ("budget", "Budget"),
    ("revisions", "Revisions"),
    ("definition_of_done", "Definition of done"),
    ("outstanding_questions", "Outstanding questions"),
    ("unconfirmed_proposals", "Unconfirmed proposals"),
]
DEFAULT_KEYS = [key for key, _ in SECTION_DEFS]

_BUDGET = ("budget", "price", "cost", "how much")
_DEADLINE = ("deadline", "timeline", "due date", "delivery date", "launch date", "when")
_REVISIONS = ("revision", "rounds of change", "changes included")
_DONE = ("definition of done", "done when", "acceptance", "finished when", "sign off", "sign-off")
_CREATIVE = ("style", "visual", "colour", "color", "tone", "theme", "creative", "mood", "music", "caption")
_AUDIENCE = ("audience", "target", "customer")
_OBJECTIVE = ("purpose", "objective", "goal", "aim")
_REFERENCES = ("reference", "inspiration", "moodboard", "mood board")
_SPECS = (
    "spec",
    "format",
    "dimension",
    "size",
    "length",
    "platform",
    "hosting",
    "domain",
    "payment method",
    "number of",
    "how many",
    "content",
    "photo",
    "description",
    "text owner",
    "language",
    "technology",
    "tool",
    "integration",
)


def section_for(category: str) -> str:
    text = (category or "").lower()
    if any(word in text for word in _BUDGET):
        return "budget"
    if any(word in text for word in _DEADLINE):
        return "deadline"
    if any(word in text for word in _REVISIONS):
        return "revisions"
    if any(word in text for word in _DONE):
        return "definition_of_done"
    if any(word in text for word in _CREATIVE):
        return "creative_direction"
    if any(word in text for word in _AUDIENCE):
        return "audience"
    if any(word in text for word in _REFERENCES):
        return "references"
    if any(word in text for word in _OBJECTIVE):
        return "objective"
    if any(word in text for word in _SPECS):
        return "specifications"
    return "deliverables"


def choice_title_and_desc(point) -> str:
    """Return ONLY the chosen option title and its description (no 'Best if' / 'Trade-off')."""
    answer = (point.answer or "").strip()
    if point.answer_source != models.Point.SOURCE_CLIENT or not answer:
        return answer
    for item in point.choices or []:
        label = (item.get("label") or "").strip()
        if label and label.lower() == answer.lower():
            description = (item.get("description") or "").strip()
            return f"{label} \u2014 {description}" if description else label
    return answer


def _choice_detail(point) -> str:
    """Add the useful words from the picked option (description and effect)."""
    answer = (point.answer or "").strip()
    if point.answer_source != models.Point.SOURCE_CLIENT or not answer:
        return answer
    for item in point.choices or []:
        label = (item.get("label") or "").strip()
        if label and label.lower() == answer.lower():
            extra = []
            description = (item.get("description") or "").strip()
            effect = (item.get("effect") or "").strip()
            if description:
                extra.append(description)
            if effect:
                extra.append(effect)
            return f"{label} \u2014 {' '.join(extra)}" if extra else label
    return answer


def _suggestion_item_text(point) -> str:
    """Latest pending suggestion for an Unclear point, as a brief item."""
    pending = point.pending_proposals()
    if not pending:
        return ""
    suggestion = (pending[-1].text or "").strip()
    if not suggestion:
        return ""
    category = point.category.strip()
    return f"{category}: {suggestion}" if suggestion.lower() != category.lower() else category


def clarified_items(brief: models.Brief) -> list[str]:
    """Only answers the client gave or explicitly accepted. Empty hides the box."""
    items = []
    for point in brief.points.prefetch_related("proposals").all().order_by("order", "id"):
        if (
            point.status == models.Point.STATUS_CONFIRMED
            and point.answer_source == models.Point.SOURCE_CLIENT
            and (point.answer or "").strip()
        ):
            items.append(_item_text(point))
            continue
        agreed = [p for p in point.proposals.all() if p.agreed and (p.text or "").strip()]
        if agreed:
            latest = agreed[-1].text.strip()
            cat = (point.category or "").strip()
            items.append(f"{cat}: {latest}" if cat else latest)
    return items


def strip_heading_prefix(heading: str, text: str) -> str:
    """Strip a repeated heading prefix like 'Objective:' or 'Audience:' only at the start."""
    clean = (text or "").strip()
    if not clean:
        return ""
    h = (heading or "").strip()
    if h and clean.lower().startswith(h.lower() + ":"):
        return clean[len(h) + 1:].strip()
    for prefix in (
        "objective:",
        "audience:",
        "budget:",
        "deadline:",
        "revisions:",
        "references:",
        "visual style:",
        "deliverables:",
        "specifications:",
        "definition of done:",
        "overview:",
    ):
        if clean.lower().startswith(prefix):
            return clean[len(prefix):].strip()
    return clean


def _item_text(point) -> str:
    category = point.category.strip()
    value = _choice_detail(point) if point.answer_source == models.Point.SOURCE_CLIENT else ""
    value = (value or point.confirmed_value or "").strip()
    value = strip_heading_prefix(category, value)
    if value:
        return value
    return category


def build_generated(brief: models.Brief) -> dict[str, dict]:
    """Return the generated content for each default section."""
    points = list(brief.points.all())
    confirmed = [point for point in points if point.status == models.Point.STATUS_CONFIRMED]
    buckets = {key: [] for key in DEFAULT_KEYS}

    for point in confirmed:
        key = section_for(point.category)
        buckets[key].append({"text": _item_text(point), "done_when": ""})

    # Unaccepted AI suggestions NEVER fill /edit/ textareas.
    # They are shown separately with Accept / Dismiss controls until accepted as "Proposed".

    buckets["overview"] = [{"text": brief.overview.strip(), "done_when": ""}] if brief.overview.strip() else []

    for link in brief.links.all():
        text = link.url if not link.note else f"{link.url} \u2014 {link.note}"
        buckets["references"].append({"text": text, "done_when": ""})

    open_questions = questions.visible_questions(brief)
    buckets["outstanding_questions"] = [
        {"text": question.text, "done_when": ""} for question in open_questions if not question.is_custom
    ]

    proposals = []
    for point in points:
        if point.status in (models.Point.STATUS_UNCLEAR, models.Point.STATUS_MISSING):
            continue  # Already shown in the main brief as a suggestion.
        for proposal in point.pending_proposals():
            proposals.append({"text": f"{point.category}: {proposal.text}", "done_when": ""})
    buckets["unconfirmed_proposals"] = proposals

    generated = {}
    for key, _title in SECTION_DEFS:
        items = buckets.get(key, [])
        generated[key] = {"items": [item for item in items if item.get("text")]}
    return generated


def _item_key(item) -> tuple:
    if not isinstance(item, dict):
        return ("", "")
    return ((item.get("text") or "").strip(), (item.get("done_when") or "").strip())


def _append_new_items(section: models.Section, content: dict) -> None:
    """Add new review items to an edited section. The user's own items are kept.

    An item that was already shown before, or that the user removed, is not added again.
    """
    items = [item for item in (section.content or {}).get("items") or [] if isinstance(item, dict)]
    known = {_item_key(item) for item in items}
    known |= {_item_key(item) for item in (section.auto_content or {}).get("items") or []}
    changed = False
    for item in content.get("items") or []:
        key = _item_key(item)
        if not key[0] or key in known:
            continue
        items.append({"text": key[0], "done_when": key[1]})
        known.add(key)
        changed = True
    if changed:
        section.content = {"items": items}


def _drop_resolved_questions(brief: models.Brief, section: models.Section) -> None:
    """Remove answered questions from an edited Outstanding questions section."""
    if section.key != "outstanding_questions":
        return
    resolved_ids = {point.id for point in brief.points.all() if not point.is_open}
    if not resolved_ids:
        return
    resolved_texts = {
        (question.text or "").strip().lower()
        for question in brief.questions.all()
        if question.point_id in resolved_ids and not question.is_custom and question.text
    }
    if not resolved_texts:
        return
    items = section.content.get("items") or []
    kept = [item for item in items if (item.get("text") or "").strip().lower() not in resolved_texts]
    if len(kept) != len(items):
        section.content = {"items": kept}


def sync_sections(brief: models.Brief, force: bool = False):
    """Update sections from the review. Edited sections are never overwritten."""
    generated = build_generated(brief)
    existing = {section.key: section for section in brief.sections.all()}

    order = 0
    for key, title in SECTION_DEFS:
        content = generated[key]
        section = existing.get(key)
        if section is None:
            models.Section.objects.create(
                brief=brief, key=key, title=title, content=content, auto_content=content, order=order
            )
        else:
            if force or not section.is_edited:
                section.content = content
                section.auto_content = content
                section.is_edited = False
                section.review_changed = False
            else:
                _drop_resolved_questions(brief, section)
                # New answers and clarifications still reach an edited section.
                _append_new_items(section, content)
                section.review_changed = content != section.auto_content
                section.auto_content = content
            section.order = order
            section.save()
        order += 1

    for section in existing.values():
        if section.is_custom:
            section.order = order
            section.save()
            order += 1


def latest_content(brief: models.Brief) -> dict[str, dict]:
    return build_generated(brief)


def save_sections(brief: models.Brief, payload: list[dict]):
    """Save editor content. payload: [{key, title, items:[{text, done_when}]}]."""
    generated = build_generated(brief)
    existing = {section.key: section for section in brief.sections.all()}
    default_rank = {key: index for index, (key, _title) in enumerate(SECTION_DEFS)}

    posted_keys = set()
    custom_order = len(SECTION_DEFS)
    for entry in payload:
        key = (entry.get("key") or "").strip()
        title = (entry.get("title") or "").strip()[:120]
        items = []
        for item in entry.get("items") or []:
            text = (item.get("text") or "").strip()
            done_when = (item.get("done_when") or "").strip()
            if text or done_when:
                items.append({"text": text, "done_when": done_when})
        content = {"items": items}

        if key in existing:
            section = existing[key]
            posted_keys.add(key)
            if section.is_custom:
                section.title = title or section.title
                section.content = content
                section.is_edited = True
                section.review_changed = False
                section.save()
            else:
                auto = generated.get(key, {"items": []})
                section.content = content
                section.is_edited = content != auto
                section.review_changed = False
                if not section.is_edited:
                    section.auto_content = content
                section.save()
        elif key.startswith("custom_"):
            models.Section.objects.create(
                brief=brief,
                key=key,
                title=title or "New section",
                content=content,
                auto_content={"items": []},
                is_edited=True,
                order=custom_order,
            )
            posted_keys.add(key)
            custom_order += 1

    # Custom sections removed in the editor are deleted. Default sections are kept.
    for key, section in existing.items():
        if section.is_custom and key not in posted_keys:
            section.delete()

    if payload:
        temp = {entry.get("key"): entry for entry in payload}
        for key, section in existing.items():
            if key in default_rank and key in temp:
                section.order = default_rank[key]
                section.save()


def use_latest(brief: models.Brief, key: str):
    generated = build_generated(brief).get(key)
    if generated is None:
        return False
    section = brief.sections.filter(key=key).first()
    if section is None:
        return False
    section.content = generated
    section.auto_content = generated
    section.is_edited = False
    section.review_changed = False
    section.save()
    return True
