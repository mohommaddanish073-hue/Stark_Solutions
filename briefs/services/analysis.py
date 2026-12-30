"""Analysis pipeline: rules, Gemini, validation, quote check, cleaning, saving."""
import logging
import re

from django.conf import settings
from django.db import transaction

from briefs import models
from briefs.services import briefgen, demo, gemini, local, questions, rules

logger = logging.getLogger("briefs")

PROJECT_TYPES = ["Website", "Logo", "Graphic Design", "Thumbnail", "Video Editing", "Writing", "Other"]

_QUOTE_MAP = {}
_QUOTE_MAP.update({ord(ch): "'" for ch in "\u2018\u2019\u201a\u201b\u2032`\u00b4"})
_QUOTE_MAP.update({ord(ch): '"' for ch in "\u201c\u201d\u201e\u201f\u00ab\u00bb\u2033"})


def _map_char(ch: str) -> str:
    return _QUOTE_MAP.get(ord(ch), ch.lower())


def build_normalized(text: str):
    """Lowercase, unify quote marks and collapse spaces. Keep a map to original positions."""
    chars, starts, ends = [], [], []
    prev_space = False
    for index, ch in enumerate(text):
        mapped = _map_char(ch)
        if mapped == " ":
            if not chars or prev_space:
                continue
            prev_space = True
        else:
            prev_space = False
        chars.append(mapped)
        starts.append(index)
        ends.append(index + 1)
    if chars and chars[-1] == " ":
        chars.pop()
        starts.pop()
        ends.pop()
    return "".join(chars), starts, ends


def normalize_quote(quote: str) -> str:
    norm, _, _ = build_normalized(quote or "")
    return norm


def find_quote(request_text: str, quote: str):
    """Return (start, end) of the quote in the original text, or None."""
    needle = normalize_quote(quote)
    if not needle:
        return None
    haystack, starts, ends = build_normalized(request_text or "")
    pos = haystack.find(needle)
    if pos == -1:
        return None
    return starts[pos], ends[pos + len(needle) - 1]


def highlight_segments(text: str, points) -> list[dict]:
    """Split the request into plain and highlighted pieces for vague words, unclear, and confirmed quotes."""
    if not text:
        return [{"text": "", "pids": "", "kind": ""}]

    length = len(text)
    char_pids: list[set[int]] = [set() for _ in range(length)]
    char_kind: list[str] = ["" for _ in range(length)]
    priority = {"": 0, "confirmed": 1, "unclear": 2, "vague": 3}

    for point in points:
        if (
            point.quote
            and point.quote_start is not None
            and point.quote_end is not None
            and point.status in (models.Point.STATUS_CONFIRMED, models.Point.STATUS_UNCLEAR)
            and 0 <= point.quote_start < point.quote_end <= length
        ):
            kind = "unclear" if point.status == models.Point.STATUS_UNCLEAR else "confirmed"
            for idx in range(point.quote_start, point.quote_end):
                char_pids[idx].add(point.id)
                if priority[kind] > priority[char_kind[idx]]:
                    char_kind[idx] = kind

    for hit in rules.find_vague_words(text):
        start = max(0, hit["start"])
        end = min(length, hit["end"])
        for idx in range(start, end):
            char_kind[idx] = "vague"

    segments = []
    start = 0
    while start < length:
        kind = char_kind[start]
        pids = char_pids[start]
        end = start + 1
        while end < length and char_kind[end] == kind and char_pids[end] == pids:
            end += 1
        segments.append(
            {
                "text": text[start:end],
                "pids": " ".join(str(p) for p in sorted(pids)),
                "kind": kind,
            }
        )
        start = end
    return segments


def _rank(status: str) -> int:
    return {"missing": 0, "unclear": 1, "confirmed": 2}.get(status, 0)


def _number_tokens(text: str) -> set[str]:
    return {token.replace(",", "").lower() for token in re.findall(r"\d[\d,.]*", text or "")}


def overview_is_safe(overview: str, request_text: str) -> bool:
    text = (overview or "").strip()
    if len(text) < 15 or len(text) > 400:
        return False
    if any(word["word"].lower() in text.lower() for word in rules.find_vague_words(text)):
        return False
    return _number_tokens(text) <= _number_tokens(request_text)


def clean_reply(reply, request_text: str, requested_type: str, user_title: str = "") -> dict:
    """Verify quotes, clean statuses, merge duplicates and build the overview."""
    points = []
    for raw in reply.points:
        category = re.sub(r"\s+", " ", raw.category).strip()[:90]
        status = raw.status
        value = (raw.value or "").strip()
        quote = (raw.source_quote or "").strip()
        qstart = qend = None

        if status == "missing":
            value, quote = "", ""
        else:
            if quote:
                found = find_quote(request_text, quote)
                if found:
                    qstart, qend = found
                else:
                    quote = ""
            if status == "confirmed" and qstart is None:
                # No verified quote: a guess must never appear as a fact.
                status = "unclear"
            if not quote:
                qstart = qend = None

        choices = []
        if status != "confirmed":
            seen_labels = set()
            for choice in raw.choices:
                label = re.sub(r"\s+", " ", choice.label).strip()
                if not label or label.lower() in seen_labels:
                    continue
                seen_labels.add(label.lower())
                choices.append(
                    {
                        "label": label,
                        "description": choice.description,
                        "effect": choice.effect,
                    }
                )
            choices = choices[:4]
        question = raw.question
        if status == "confirmed":
            question = None
        elif not question:
            question = f"Could you confirm the details for \u201c{category}\u201d?"
        priority = raw.priority if 1 <= raw.priority <= 6 else 3
        suggestion = ""
        if status != "confirmed":
            # A suggestion must be a concrete value, never a question or request for links.
            raw_sugg = " ".join((raw.suggestion or "").split())[:300]
            sugg_lower = raw_sugg.lower()
            is_ref = "reference" in category.lower() or "inspiration" in category.lower()
            looks_like_question = (
                raw_sugg.endswith("?")
                or sugg_lower.startswith(("please ", "could you", "can you", "what ", "which ", "how ", "when ", "provide ", "share ", "send "))
            )
            if is_ref:
                if not question or question.startswith("Could you confirm the details for"):
                    question = "Please share websites you like"
                suggestion = ""
            elif looks_like_question:
                if not question or question.startswith("Could you confirm the details for"):
                    question = raw_sugg
                suggestion = ""
            else:
                suggestion = raw_sugg
        points.append(
            {
                "category": category,
                "value": value,
                "status": status,
                "quote": quote,
                "quote_start": qstart,
                "quote_end": qend,
                "reason": (raw.reason or "").strip(),
                "priority": priority,
                "choices": choices,
                "question": question,
                "suggestion": suggestion,
            }
        )

    merged, order = {}, []
    for point in points:
        key = re.sub(r"[^a-z0-9]+", " ", point["category"].lower()).strip()
        if key in merged:
            if _rank(point["status"]) > _rank(merged[key]["status"]):
                merged[key] = point
        else:
            merged[key] = point
            order.append(key)
    points = [merged[key] for key in order][: settings.MAX_POINTS]

    type_lookup = {name.lower(): name for name in PROJECT_TYPES}
    if requested_type in PROJECT_TYPES:
        project_type = requested_type
    else:
        project_type = type_lookup.get((reply.project_type or "").strip().lower(), "Other")

    overview = reply.overview.strip()
    if not overview_is_safe(overview, request_text):
        confirmed = [p for p in points if p["status"] == "confirmed"]
        names = []
        for point in confirmed:
            if point["value"] and point["value"].lower() != point["category"].lower():
                names.append(f"{point['category']} ({point['value']})")
            else:
                names.append(point["category"])
        if names:
            overview = f"A {project_type} project. Confirmed so far: " + "; ".join(names) + "."
        else:
            overview = f"A {project_type} request with no confirmed points yet."

    title = (user_title or "").strip()[:120] or (reply.project_title or "").strip()[:120] or "Untitled brief"
    return {"title": title, "project_type": project_type, "overview": overview[:700], "points": points}


def run_analysis(request_text: str, requested_type: str, user_title: str = ""):
    """Rules, then Gemini (or the demo sample), then cleaning. Returns (clean, findings).

    When Gemini fails for any reason, a rule-based fallback reply is used once.
    """
    findings = rules.analyze(request_text)
    used_fallback = False
    if settings.BRIEFREADY_DEMO_MODE:
        reply = demo.analyze(request_text)
    else:
        try:
            reply = gemini.request_analysis(request_text, requested_type, findings)
        except Exception as exc:  # noqa: BLE001 - any AI failure falls back to rules
            logger.warning(
                "Gemini analysis failed (%s); using rule-based fallback.",
                getattr(exc, "code", type(exc).__name__),
            )
            reply = local.analyze(request_text, requested_type)
            used_fallback = True
    clean = clean_reply(reply, request_text, requested_type, user_title)
    clean["fallback"] = used_fallback
    return clean, findings


def _write_analysis(brief: models.Brief, clean: dict, request_text: str):
    brief.project_type = clean["project_type"]
    brief.original_request = request_text
    brief.overview = clean["overview"]
    brief.analysis_source = (
        models.Brief.ANALYSIS_BASIC if clean.get("fallback") else models.Brief.ANALYSIS_AI
    )
    brief.save()

    for point in list(brief.points.all()):
        point.delete()

    created = []
    for index, data in enumerate(clean["points"]):
        created.append(
            models.Point.objects.create(
                brief=brief,
                category=data["category"],
                value=data["value"],
                status=data["status"],
                ai_status=data["status"],
                quote=data["quote"],
                quote_start=data["quote_start"],
                quote_end=data["quote_end"],
                reason=data["reason"],
                priority=data["priority"],
                choices=data["choices"],
                order=index + 1,
            )
        )
    question_texts = {point.id: data["question"] for point, data in zip(created, clean["points"])}
    questions.create_for_points(brief, created, question_texts)
    # Gemini's suggestions for open points are saved as pending proposals.
    for point, data in zip(created, clean["points"]):
        suggestion = (data.get("suggestion") or "").strip()
        if suggestion and point.is_open:
            models.Proposal.objects.create(point=point, text=suggestion, agreed=False)
    briefgen.sync_sections(brief, force=True)


def save_new_brief(owner_id: str, clean: dict, request_text: str, links=None) -> models.Brief:
    with transaction.atomic():
        brief = models.Brief.objects.create(
            owner_id=owner_id,
            title=clean["title"],
            project_type=clean["project_type"],
            original_request=request_text,
            overview=clean["overview"],
        )
        for url, note in links or []:
            models.ReferenceLink.objects.create(brief=brief, url=url, note=note)
        _write_analysis(brief, clean, request_text)
    return brief


def replace_analysis(brief: models.Brief, clean: dict, request_text: str) -> models.Brief:
    """Re-analysis keeps the old data until the new analysis has fully succeeded."""
    with transaction.atomic():
        models.ReferenceLink.objects.filter(brief=brief, point__isnull=False).update(point=None)
        brief.questions.all().delete()
        _write_analysis(brief, clean, request_text)
    return brief


def walkthrough_clean() -> dict:
    """The cleaned section 9 example. Used by tests and the README."""
    reply = demo.demo_reply()
    return clean_reply(reply, demo.DEMO_SAMPLE, "")
