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


# General deliverable / project nouns used to confirm Objective when the client states what to build.
_DELIVERABLE_NOUNS = (
    "e-commerce website", "ecommerce website", "online store", "landing page",
    "web app", "webapp", "mobile app", "web site", "webpage", "web page",
    "booking system", "tracking site", "pitch deck", "business card",
    "website", "site", "app", "portfolio", "e-commerce", "ecommerce",
    "store", "shop", "marketplace", "dashboard", "portal", "platform",
    "system", "software", "tool", "crm", "erp", "api", "bot", "chatbot",
    "logo", "branding", "brand identity", "brand", "poster", "banner",
    "flyer", "brochure", "menu", "label", "packaging", "illustration",
    "graphic", "thumbnail", "video", "reel", "animation", "article",
    "blog", "newsletter", "deck", "presentation", "slides", "script",
    "ebook", "book", "report", "guide", "plugin", "extension", "theme",
    "template", "tracker", "directory", "forum", "catalog", "catalogue",
    "resume", "cv", "invitation", "invite", "infographic", "card",
)
_DELIVERABLE_RE = re.compile(
    r"(?<![\w-])(" + "|".join(re.escape(w) for w in sorted(_DELIVERABLE_NOUNS, key=len, reverse=True)) + r")(?![\w-])",
    flags=re.IGNORECASE,
)
_ACTION_VERBS = ("build", "make", "create", "design", "develop", "launch", "write", "edit", "redesign", "rebuild", "set up")
_STOP_CONNECTORS = {"a", "an", "the", "my", "our", "me", "us", "to", "of", "and", "or", "with", "in", "on", "at", "by", "that", "which"}


def _clean_article(next_word: str) -> str:
    return "an" if next_word[:1].lower() in ("a", "e", "i", "o", "u") else "a"


def _extract_stated_objective(request_text: str, extra_vague_spans: list[tuple[int, int]] | None = None) -> tuple[str, str, int, int] | None:
    """Return (value, exact_quote, start, end) when the request clearly names what to build.

    Works generally across project types (not tied to any single sentence). Excludes all
    vague words (both fallback list and AI-detected spans) from the confirmed Objective
    value while preserving a verified verbatim source_quote from the request.
    """
    text = request_text or ""
    if not text.strip():
        return None
    match = _DELIVERABLE_RE.search(text)
    if not match:
        return None

    noun_start, noun_end = match.start(), match.end()
    noun_text = text[noun_start:noun_end].strip()

    # Combine fallback + AI-detected vague spans so no vague word leaks into Objective.
    vague_spans = [(h["start"], h["end"]) for h in rules.find_vague_words(text)]
    if extra_vague_spans:
        vague_spans.extend(extra_vague_spans)

    def _is_vague_span(s: int, e: int) -> bool:
        return any(s < ve and e > vs for vs, ve in vague_spans)

    sent_start = max(
        text.rfind(".", 0, noun_start),
        text.rfind("!", 0, noun_start),
        text.rfind("?", 0, noun_start),
        text.rfind("\n", 0, noun_start),
    ) + 1
    before = text[sent_start:noun_start]
    before_tokens = list(re.finditer(r"[A-Za-z0-9'-]+", before))

    # Capture non-vague modifier words right before the deliverable noun (e.g. "cafe app", "parcel tracking site").
    # Skip over vague words / commas while scanning for an action verb earlier in the sentence.
    left_tokens = []
    action_verb = ""
    skipping_to_verb = False
    for tok in reversed(before_tokens):
        ts, te = sent_start + tok.start(), sent_start + tok.end()
        word = tok.group(0)
        wl = word.lower()
        if wl in _ACTION_VERBS:
            action_verb = wl
            break
        if _is_vague_span(ts, te):
            skipping_to_verb = True
            continue
        if wl in _STOP_CONNECTORS or wl in ("need", "want", "i", "we", "please", "should", "must", "can", "will", "would", "like", "looking", "help"):
            skipping_to_verb = True
            continue
        if not skipping_to_verb and len(left_tokens) < 2:
            left_tokens.insert(0, (word, ts, te))

    # Extend right across an adjacent deliverable noun (e.g. "portfolio" + "website") and a short "for ..." clause.
    right_tokens = []
    sent_end_candidates = [
        i for i in (text.find(".", noun_end), text.find("!", noun_end), text.find("?", noun_end), text.find(",", noun_end), text.find("\n", noun_end))
        if i != -1
    ]
    sent_end = min(sent_end_candidates) if sent_end_candidates else len(text)
    after = text[noun_end:sent_end]
    after_words = list(re.finditer(r"[A-Za-z0-9'-]+", after))
    noun_parts = [noun_text]
    for idx_w, tok in enumerate(after_words):
        ts, te = noun_end + tok.start(), noun_end + tok.end()
        word = tok.group(0)
        wl = word.lower()
        if idx_w == 0 and not _is_vague_span(ts, te) and _DELIVERABLE_RE.fullmatch(word):
            noun_parts.append(word)
            noun_end = te
            continue
        if wl in ("for", "about"):
            tail = []
            for nxt in after_words[idx_w + 1 : idx_w + 5]:
                ns, ne = noun_end + nxt.start(), noun_end + nxt.end()
                nw = nxt.group(0)
                if _is_vague_span(ns, ne):
                    continue
                if nw.lower() in ("budget", "deadline", "by", "within", "before", "until", "with", "cost", "price", "under", "rs", "inr", "usd"):
                    break
                tail.append(nw)
            if tail:
                right_tokens.append(word)
                right_tokens.extend(tail)
            break
        if _is_vague_span(ts, te):
            continue
        if wl in ("with", "by", "before", "until", "within", "budget", "cost", "price", "under", "and", "or", "but", "it", "that"):
            break
        break

    phrase_parts = [w for w, _, _ in left_tokens] + noun_parts + right_tokens
    phrase = re.sub(r"\s+", " ", " ".join(phrase_parts)).strip()
    if action_verb and phrase:
        first_word = phrase.split()[0]
        article = _clean_article(first_word)
        value = f"{action_verb.capitalize()} {article} {phrase}"
    else:
        value = phrase

    # Pick the longest contiguous verbatim substring in request_text for strict quote verification.
    q_start = left_tokens[0][1] if left_tokens else noun_start
    q_end = noun_end
    if right_tokens:
        candidate = f"{text[q_start:noun_end]} {' '.join(right_tokens)}"
        pos = text.find(candidate, q_start)
        if pos != -1:
            q_start, q_end = pos, pos + len(candidate)
    quote = text[q_start:q_end].strip()
    if not quote:
        quote, q_start, q_end = text[noun_start:noun_end].strip(), noun_start, noun_end
    return value, quote, q_start, q_end


def highlight_segments(text: str, points) -> list[dict]:
    """Highlight ONLY vague words in the client request. Non-vague words stay unmarked."""
    if not text:
        return [{"text": "", "pids": "", "kind": ""}]

    length = len(text)
    char_pids: list[set[int]] = [set() for _ in range(length)]
    char_kind: list[str] = ["" for _ in range(length)]

    for point in points:
        if (
            point.quote
            and point.quote_start is not None
            and point.quote_end is not None
            and point.status == models.Point.STATUS_UNCLEAR
            and 0 <= point.quote_start < point.quote_end <= length
        ):
            is_vague_point = (
                (point.value or "").strip().lower() == point.quote.strip().lower()
                and len(point.quote.strip().split()) <= 4
                and (
                    (point.category or "").strip() in rules.VAGUE_CATEGORIES
                    or (point.category or "").strip().lower() in ("visual style", "deadline", "quantity", "budget")
                )
            )
            if is_vague_point:
                for idx in range(point.quote_start, point.quote_end):
                    char_pids[idx].add(point.id)
                    char_kind[idx] = "vague"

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


def clean_reply(reply, request_text: str, requested_type: str, user_title: str = "", vague_items: list[dict] | None = None) -> dict:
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
        cat_key = re.sub(r"[^a-z0-9]+", " ", point["category"].lower()).strip()
        is_vague_item = (
            point["status"] == "unclear"
            and point["quote"]
            and point["value"].strip().lower() == point["quote"].strip().lower()
        )
        key = (
            f"{cat_key}::vague::{point['quote'].strip().lower()}"
            if is_vague_item
            else cat_key
        )
        if key in merged:
            if _rank(point["status"]) > _rank(merged[key]["status"]):
                merged[key] = point
        else:
            merged[key] = point
            order.append(key)
    points = [merged[key] for key in order][: settings.MAX_POINTS]

    # Drop combined vague-word points (e.g. "Visual style: fresh and classy") so only
    # one Unclear item per vague word exists.
    _vw_set = {h["word"].lower() for h in rules.find_vague_words(request_text)}
    _vw_set.update((item.get("word") or "").strip().lower() for item in (vague_items or []) if item.get("word"))
    if _vw_set:
        filtered_points = []
        for p in points:
            if p["status"] == "unclear" and _combined_vague_words(p.get("value") or "", _vw_set):
                continue
            filtered_points.append(p)
        points = filtered_points

    # Ensure Objective is Confirmed using the client's own non-vague words whenever the request
    # clearly states what to build — even if AI echoed vague words inside Objective or left it Missing.
    extra_vague_spans = [
        (item["start"], item["end"])
        for item in (vague_items or [])
        if isinstance(item.get("start"), int) and isinstance(item.get("end"), int)
    ]
    vague_word_set = {h["word"].lower() for h in rules.find_vague_words(request_text)}
    vague_word_set.update((item.get("word") or "").strip().lower() for item in (vague_items or []) if item.get("word"))

    def _contains_vague(val: str) -> bool:
        vl = (val or "").lower()
        for vw in vague_word_set:
            if vw and re.search(r"(?<![\w-])" + re.escape(vw) + r"(?![\w-])", vl):
                return True
        return False

    stated_obj = _extract_stated_objective(request_text, extra_vague_spans=extra_vague_spans)
    if stated_obj is not None:
        obj_value, obj_quote, obj_start, obj_end = stated_obj
        obj_point = next(
            (p for p in points if p["category"].strip().lower() == "objective"),
            None,
        )
        if obj_point is None:
            points.insert(
                0,
                {
                    "category": "Objective",
                    "value": obj_value,
                    "status": "confirmed",
                    "quote": obj_quote,
                    "quote_start": obj_start,
                    "quote_end": obj_end,
                    "reason": "The client stated what to build in the request.",
                    "priority": 1,
                    "choices": [],
                    "question": None,
                    "suggestion": "",
                },
            )
            points = points[: settings.MAX_POINTS]
        elif (
            obj_point["status"] != "confirmed"
            or obj_point["quote_start"] is None
            or _contains_vague(obj_point["value"])
        ):
            obj_point["value"] = obj_value
            obj_point["status"] = "confirmed"
            obj_point["quote"] = obj_quote
            obj_point["quote_start"] = obj_start
            obj_point["quote_end"] = obj_end
            obj_point["reason"] = "The client stated what to build in the request."
            obj_point["priority"] = 1
            obj_point["choices"] = []
            obj_point["question"] = None
            obj_point["suggestion"] = ""
        else:
            # Already confirmed with a verified non-vague client quote; never attach an AI suggestion.
            obj_point["suggestion"] = ""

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
    vague_items = rules.detect_vague(request_text)
    if vague_items:
        findings["vague_words"] = [
            {"word": item["word"], "start": item["start"], "end": item["end"]}
            for item in vague_items
        ]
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
    clean = clean_reply(reply, request_text, requested_type, user_title, vague_items=vague_items)
    clean["fallback"] = used_fallback
    clean["vague_items"] = vague_items
    return clean, findings


CORE_CHECKLIST = [
    ("Objective", ("objective", "goal", "purpose"), 1, "What is the main goal of this project?"),
    ("Audience", ("audience", "target audience", "users"), 3, "Who will use this system or website?"),
    ("Deliverables", ("deliverables", "deliverables/features", "deliverable"), 3, "What key features or deliverables should be included?"),
    ("Budget", ("budget", "cost", "pricing"), 2, "What budget range do you have in mind?"),
    ("Deadline", ("deadline", "timeline", "launch date"), 2, "By what date do you need it finished?"),
    ("References", ("references", "reference", "inspiration"), 4, "Do you have examples or reference links you like?"),
    ("Revisions", ("revisions", "revision", "revision rounds"), 5, "How many revision rounds should be included?"),
    ("Definition of done", ("definition of done", "acceptance criteria", "done when"), 5, "What must work before you call this project finished?"),
]


def _has_core_category(existing_cats: set[str], aliases: tuple[str, ...]) -> bool:
    for alias in aliases:
        if alias in existing_cats:
            return True
    return False


def _combined_vague_words(value: str, vague_words: set[str]) -> list[str]:
    """If value is made solely of 2+ vague words + connectors (e.g. 'fresh and classy'),
    return the matched individual vague words; otherwise return [].
    """
    raw = (value or "").strip().lower()
    if not raw or not vague_words:
        return []
    tokens = re.findall(r"[a-z0-9'-]+", raw)
    connectors = {"and", "or", "yet", "very", "really", "super", "quite", "too", "a", "an", "the"}
    matched = []
    idx = 0
    # Check longest matching vague phrases first
    ordered = sorted(vague_words, key=len, reverse=True)
    while idx < len(tokens):
        tok = tokens[idx]
        if tok in connectors:
            idx += 1
            continue
        hit = None
        for vw in ordered:
            vw_toks = re.findall(r"[a-z0-9'-]+", vw)
            if vw_toks and tokens[idx : idx + len(vw_toks)] == vw_toks:
                hit = vw_toks
                break
        if hit is None:
            return []
        matched.append(" ".join(hit))
        idx += len(hit)
    unique = []
    for w in matched:
        if w not in unique:
            unique.append(w)
    return unique if len(unique) >= 2 else []


def dedupe_combined_vague_points(brief: models.Brief) -> int:
    """Remove combined vague-word points (e.g. 'Visual style: fresh and classy') on existing
    briefs while preserving any saved answers or proposals on surviving single-word points.
    """
    all_pts = list(brief.points.prefetch_related("proposals").all())
    vague_set = {h["word"].lower() for h in rules.find_vague_words(brief.original_request or "")}
    for p in all_pts:
        v = (p.value or "").strip().lower()
        q = (p.quote or "").strip().lower()
        if p.status == models.Point.STATUS_UNCLEAR and v and v == q and len(v.split()) == 1:
            vague_set.add(v)
    if not vague_set:
        return 0

    by_word = {}
    for p in all_pts:
        v = (p.value or "").strip().lower()
        if v:
            by_word.setdefault(v, p)

    removed = 0
    for p in all_pts:
        if p.status == models.Point.STATUS_CONFIRMED and p.answer_source == models.Point.SOURCE_CLIENT:
            # Never delete a client-confirmed point!
            continue
        parts = _combined_vague_words(p.value, vague_set)
        if not parts:
            continue
        # Only remove when at least one single-word item exists (or create survivors below).
        targets = [by_word[w] for w in parts if w in by_word and by_word[w].id != p.id]
        if not targets:
            continue
        # Preserve any saved answer or pending proposals onto the first surviving item.
        if (p.answer or "").strip():
            for t in targets:
                if not (t.answer or "").strip():
                    t.answer = p.answer
                    t.answer_source = p.answer_source
                    t.answer_at = p.answer_at
                    t.save(update_fields=["answer", "answer_source", "answer_at"])
                    break
        for pr in list(p.proposals.all()):
            if not targets[0].proposals.filter(text=pr.text).exists():
                pr.point = targets[0]
                pr.save(update_fields=["point"])
        p.delete()
        removed += 1
    return removed


def ensure_core_items(brief: models.Brief) -> int:
    """Idempotently add any missing core checklist items and clean combined vague duplicates
    without overwriting any existing points or client answers.
    """
    dedupe_combined_vague_points(brief)
    existing = list(brief.points.all())
    existing_cats = {re.sub(r"\s+", " ", (p.category or "").strip().lower()) for p in existing}
    next_order = max((p.order for p in existing), default=0) + 1
    created_count = 0

    for category, aliases, priority, question in CORE_CHECKLIST:
        if _has_core_category(existing_cats, aliases):
            continue
        point = models.Point.objects.create(
            brief=brief,
            category=category,
            value="",
            status=models.Point.STATUS_MISSING,
            ai_status=models.Point.STATUS_MISSING,
            quote="",
            reason="Required core checklist item not stated in the request.",
            priority=priority,
            order=next_order,
        )
        models.Question.objects.create(
            brief=brief,
            point=point,
            text=question,
            order=priority,
            is_custom=False,
        )
        existing_cats.add(category.lower())
        next_order += 1
        created_count += 1

    if created_count:
        briefgen.sync_sections(brief, force=False)
    return created_count


def _write_analysis(brief: models.Brief, clean: dict, request_text: str):
    brief.project_type = clean["project_type"]
    brief.original_request = request_text
    brief.overview = clean["overview"]
    brief.analysis_source = (
        models.Brief.ANALYSIS_BASIC if clean.get("fallback") else models.Brief.ANALYSIS_AI
    )
    brief.save()

    # Ensure every detected vague word is saved as its own Unclear Point (no duplicates).
    existing_spans = {
        (data["quote_start"], data["quote_end"])
        for data in clean["points"]
        if data.get("quote_start") is not None and data.get("quote_end") is not None
    }
    existing_vague_words = {
        (data.get("value") or "").strip().lower()
        for data in clean["points"]
        if data.get("status") == "unclear" and (data.get("value") or "").strip()
    }
    vague_items = clean.get("vague_items") or []
    all_points_data = list(clean["points"])
    for item in vague_items:
        span = (item["start"], item["end"])
        wkey = item["word"].strip().lower()
        if span in existing_spans or wkey in existing_vague_words:
            continue
        existing_spans.add(span)
        existing_vague_words.add(wkey)
        all_points_data.append(
            {
                "category": item["category"],
                "value": item["word"],
                "status": "unclear",
                "quote": item["word"],
                "quote_start": item["start"],
                "quote_end": item["end"],
                "reason": item["reason"],
                "priority": 6 if item["category"] in ("Look", "Feel") else 3,
                "choices": [],
                "question": item["question"],
                "suggestion": "",
            }
        )

    # Guarantee all 8 core items + domain-specific fallback questions (up to 5) exist on new briefs.
    existing_cats = {
        re.sub(r"\s+", " ", (d.get("category") or "").strip().lower())
        for d in all_points_data
    }
    for category, aliases, priority, question in CORE_CHECKLIST:
        if _has_core_category(existing_cats, aliases):
            continue
        existing_cats.add(category.lower())
        all_points_data.append(
            {
                "category": category,
                "value": "",
                "status": "missing",
                "quote": "",
                "quote_start": None,
                "quote_end": None,
                "reason": "Required core checklist item not stated in the request.",
                "priority": priority,
                "choices": [],
                "question": question,
                "suggestion": "",
            }
        )
    for category, priority, question in local.project_specific_questions(request_text):
        ck = category.lower()
        if ck in existing_cats:
            continue
        existing_cats.add(ck)
        all_points_data.append(
            {
                "category": category,
                "value": "",
                "status": "missing",
                "quote": "",
                "quote_start": None,
                "quote_end": None,
                "reason": "Important project-specific detail not stated in the request.",
                "priority": priority,
                "choices": [],
                "question": question,
                "suggestion": "",
            }
        )

    for point in list(brief.points.all()):
        point.delete()

    created = []
    for index, data in enumerate(all_points_data):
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
    question_texts = {point.id: data["question"] for point, data in zip(created, all_points_data)}
    questions.create_for_points(brief, created, question_texts)
    # Gemini's suggestions for open points are saved as pending proposals.
    for point, data in zip(created, all_points_data):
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
    """Re-analysis keeps the old data until the new analysis has fully succeeded,
    and preserves existing client answers without duplicating vague-word items.
    """
    with transaction.atomic():
        saved_answers_by_word = {}
        saved_answers_by_cat = {}
        for old in brief.points.all():
            if old.answer_source == models.Point.SOURCE_CLIENT and (old.answer or "").strip():
                payload = (old.answer, old.answer_source, old.answer_at)
                if (old.value or "").strip():
                    saved_answers_by_word[old.value.strip().lower()] = payload
                if (old.category or "").strip():
                    saved_answers_by_cat[old.category.strip().lower()] = payload

        models.ReferenceLink.objects.filter(brief=brief, point__isnull=False).update(point=None)
        brief.questions.all().delete()
        _write_analysis(brief, clean, request_text)

        restored = False
        for point in brief.points.all():
            wkey = (point.value or "").strip().lower()
            ckey = (point.category or "").strip().lower()
            match = saved_answers_by_word.get(wkey) or (
                saved_answers_by_cat.get(ckey) if not point.quote_verified else None
            )
            if match:
                point.answer, point.answer_source, point.answer_at = match
                point.status = models.Point.STATUS_CONFIRMED
                point.save(update_fields=["answer", "answer_source", "answer_at", "status"])
                restored = True
        if restored:
            briefgen.sync_sections(brief, force=False)
    return brief


def walkthrough_clean() -> dict:
    """The cleaned section 9 example. Used by tests and the README."""
    reply = demo.demo_reply()
    return clean_reply(reply, demo.DEMO_SAMPLE, "")
