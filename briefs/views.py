"""Views for BriefReady. Views stay thin; logic lives in briefs.services."""
import json
import logging
import mimetypes
import os
import time
import uuid

from django.conf import settings
from django.core.cache import cache
from django.core.files.base import ContentFile
from django.db import transaction
from django.http import FileResponse, Http404, HttpResponse, JsonResponse
from django.shortcuts import redirect, render
from django.template.loader import render_to_string
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.csrf import ensure_csrf_cookie
from django.views.decorators.http import require_GET, require_POST

from briefs import forms, models
from briefs.services import analysis, briefgen, clarify_choices, demo, export, gemini, image_gen, questions, rules, scoring, style_preview

logger = logging.getLogger("briefs")


def custom_404(request, exception=None):
    exc_text = str(exception or "").lower()
    is_missing_brief = (
        "brief not found" in exc_text
        or request.path.startswith("/briefs/")
    )
    return render(
        request,
        "404.html",
        {"is_missing_brief": is_missing_brief},
        status=404,
    )


def custom_500(request):
    return render(request, "500.html", status=500)


# --- Helpers -----------------------------------------------------------------
def _get_owner_id(request) -> str:
    owner = request.session.get("briefready_owner")
    if not owner:
        owner = uuid.uuid4().hex
        request.session["briefready_owner"] = owner
    return owner


def _owned_brief(request, brief_id) -> models.Brief:
    owner = _get_owner_id(request)
    brief = models.Brief.objects.filter(pk=brief_id, owner_id=owner).first()
    if brief is None:
        raise Http404("Brief not found")
    return brief


def _owned_point(brief, point_id) -> models.Point:
    point = brief.points.filter(pk=point_id).first()
    if point is None:
        raise Http404("Point not found")
    return point


def _json_error(message: str, status: int = 400, fields=None, code: str = ""):
    return JsonResponse({"ok": False, "message": message, "fields": fields or {}, "code": code}, status=status)


def _payload(request):
    """Return a dict for JSON or form bodies, or None when JSON is malformed."""
    content_type = request.content_type or ""
    if "application/json" in content_type:
        try:
            data = json.loads(request.body.decode("utf-8") or "{}")
        except Exception:  # noqa: BLE001 - malformed JSON from the client
            return None
        return data if isinstance(data, dict) else None
    return {key: request.POST.get(key, "") for key in request.POST.keys()}


def _allow_analysis(request, owner: str) -> bool:
    session_key = f"br:analysis:session:{owner}"
    cache.add(session_key, 0, None)
    try:
        session_count = cache.incr(session_key)
    except ValueError:
        cache.set(session_key, 1, None)
        session_count = 1
    forwarded = (request.META.get("HTTP_X_FORWARDED_FOR") or "").split(",")[0].strip()
    ip = forwarded or request.META.get("REMOTE_ADDR") or "unknown"
    ip_key = f"br:analysis:ip:{ip}:{int(time.time() // 3600)}"
    cache.add(ip_key, 0, 3700)
    try:
        ip_count = cache.incr(ip_key)
    except ValueError:
        cache.set(ip_key, 1, 3700)
        ip_count = 1
    return (
        session_count <= settings.ANALYSIS_LIMIT_PER_SESSION
        and ip_count <= settings.ANALYSIS_LIMIT_PER_IP_HOUR
    )


def _record(point, *, old_value, new_value, old_status, new_status, actor):
    models.Change.objects.create(
        point=point,
        old_value=old_value or "",
        new_value=new_value or "",
        old_status=old_status or "",
        new_status=new_status or "",
        actor=actor,
    )


def _after_change(brief: models.Brief):
    briefgen.sync_sections(brief)
    brief.save(update_fields=["updated_at"])


def _brief_row(brief) -> dict:
    points = list(brief.points.all())
    score = scoring.compute_score(points)
    open_count = sum(1 for point in points if point.is_open)
    return {
        "brief": brief,
        "id": brief.id,
        "title": brief.title,
        "state": brief.state_label,
        "state_key": brief.state,
        "date": brief.created_at,
        "percent": score["percent"],
        "band": score["band"],
        "open": open_count,
        "points": len(points),
    }


# --- Public and list pages ---------------------------------------------------
@require_GET
def healthz(request):
    """Lightweight health check endpoint for Render (no session or redirect)."""
    return HttpResponse("ok", content_type="text/plain")


def landing(request):
    return render(request, "landing.html")


@ensure_csrf_cookie
def dashboard(request):
    owner = _get_owner_id(request)
    briefs = list(
        models.Brief.objects.filter(owner_id=owner).prefetch_related("points__proposals")
    )
    rows = [_brief_row(brief) for brief in briefs]
    return render(
        request,
        "dashboard.html",
        {"briefs": rows[:5], "total": len(rows), "has_briefs": bool(rows)},
    )


@ensure_csrf_cookie
def my_briefs(request):
    owner = _get_owner_id(request)
    query = (request.GET.get("q") or "").strip()[:120]
    briefs = models.Brief.objects.filter(owner_id=owner).prefetch_related("points__proposals")
    if query:
        briefs = briefs.filter(title__icontains=query)
    rows = [_brief_row(brief) for brief in briefs]
    return render(request, "my_briefs.html", {"briefs": rows, "query": query})


def help_page(request):
    return render(request, "help.html", {"vague_words": rules.VAGUE_WORDS})


# --- New brief ---------------------------------------------------------------
def _link_rows(urls, notes):
    urls = list(urls) or [""]
    notes = list(notes)
    while len(notes) < len(urls):
        notes.append("")
    rows = [{"url": urls[i].strip(), "note": (notes[i] or "").strip()} for i in range(len(urls))]
    if not rows:
        rows = [{"url": "", "note": ""}]
    return rows[: settings.MAX_REFERENCE_LINKS + 3]


def new_brief(request):
    if request.method == "POST":
        form = forms.NewBriefForm(request.POST)
        urls = request.POST.getlist("link_url")
        notes = request.POST.getlist("link_note")
        links, link_errors = forms.validate_links(urls, notes)
        context = {
            "form": form,
            "link_rows": _link_rows(urls, notes),
            "link_errors": link_errors,
            "max_links": settings.MAX_REFERENCE_LINKS,
        }
        if not form.is_valid() or link_errors:
            return render(request, "new_brief.html", context)

        owner = _get_owner_id(request)
        request_text = form.cleaned_data["request_text"]
        if not _allow_analysis(request, owner):
            context["limit_error"] = "The analysis limit is reached. Try again later."
            return render(request, "new_brief.html", context)

        try:
            clean, findings = analysis.run_analysis(
                request_text, form.cleaned_data["project_type"], form.cleaned_data["title"]
            )
        except (gemini.AnalysisError, demo.DemoScopeError) as exc:
            context["analysis_error"] = exc.user_message
            context["error_code"] = exc.code
            context["findings"] = rules.analyze(request_text)
            return render(request, "new_brief.html", context)

        brief = analysis.save_new_brief(owner, clean, request_text, links)
        return redirect("briefs:review", brief_id=brief.id)

    form = forms.NewBriefForm()
    return render(
        request,
        "new_brief.html",
        {"form": form, "link_rows": [{"url": "", "note": ""}], "max_links": settings.MAX_REFERENCE_LINKS},
    )


# --- Review ------------------------------------------------------------------
def _point_row(point) -> dict:
    proposals = list(point.proposals.all())
    verified = point.quote_verified
    return {
        "id": point.id,
        "name": point.display_name,
        "category": point.category,
        "value": point.confirmed_value,
        "status": point.status,
        "key": point.effective_key,
        "label": point.effective_label,
        "is_open": point.is_open,
        "quote": point.quote if verified else "",
        "quote_start": point.quote_start if verified else None,
        "quote_end": point.quote_end if verified else None,
        "reason": point.reason,
        "answer": point.answer,
        "answer_source": point.answer_source,
        "answer_at": point.answer_at,
        "pending": [proposal for proposal in proposals if not proposal.agreed],
        "agreed": [proposal for proposal in proposals if proposal.agreed],
        "changes": list(point.changes.all())[:10],
        "choices": point.choices,
    }


NOT_DECIDED_VALUE = "Not decided yet / None"
NO_REFERENCES_VALUE = "No references"
_NOT_DECIDED_CATEGORIES = {"budget", "deadline"}
_REFERENCES_CATEGORIES = {"references", "reference", "inspiration"}


def _is_references_category(category: str) -> bool:
    return (category or "").strip().lower() in _REFERENCES_CATEGORIES


def _allows_not_decided(category: str) -> bool:
    return (category or "").strip().lower() in _NOT_DECIDED_CATEGORIES


def _review_context(brief: models.Brief) -> dict:
    analysis.ensure_core_items(brief)
    points = list(brief.points.prefetch_related("proposals", "changes", "questions"))
    score = scoring.compute_score(points)
    segments = analysis.highlight_segments(brief.original_request, points)
    visible = questions.visible_questions(brief)
    groups = {"confirmed": [], "unclear": [], "missing": [], "na": []}
    for point in points:
        row = _point_row(point)
        bucket = point.status if point.status in groups else "unclear"
        groups[bucket].append(row)
    counts = {
        "all": len(points),
        "confirmed": len(groups["confirmed"]),
        "unclear": len(groups["unclear"]),
        "missing": len(groups["missing"]),
        "na": len(groups["na"]),
    }
    points_by_id = {point.id: point for point in points}

    def _question_row(question):
        point = points_by_id.get(question.point_id) if question.point_id else None
        choices = []
        if point is not None and point.is_open:
            for index, item in enumerate(point.choices or []):
                label = (item.get("label") or "").strip()
                if not label:
                    continue
                choices.append(
                    {
                        "index": index,
                        "point_id": point.id,
                        "label": label,
                        "description": (item.get("description") or "").strip(),
                        "effect": (item.get("effect") or "").strip(),
                    }
                )
        return {
            "id": question.id,
            "text": question.text,
            "is_custom": question.is_custom,
            "point_id": question.point_id,
            "choices": choices,
        }

    question_rows = [_question_row(question) for question in visible]
    preview = style_preview.build_preview(brief, points)
    return {
        "brief": brief,
        "score": score,
        "segments": segments,
        "has_vague_highlights": any(seg["kind"] == "vague" for seg in segments),
        "has_unclear_highlights": any(seg["kind"] == "unclear" for seg in segments),
        "has_confirmed_highlights": any(seg["kind"] == "confirmed" for seg in segments),
        "style_preview": preview,
        "groups": groups,
        "counts": counts,
        "questions": question_rows,
        "clarifications": briefgen.clarified_items(brief),
        "question_texts": [q.text for q in visible],
        "open_count": counts["unclear"] + counts["missing"],
        "first_question": question_rows[0]["id"] if question_rows else None,
        "first_pending_point": next(
            (row["id"] for bucket in ("unclear", "missing") for row in groups[bucket]), None
        ),
        "basic_analysis": brief.analysis_source == models.Brief.ANALYSIS_BASIC,
    }


def _review_payload(request, brief: models.Brief, toast: str = "") -> JsonResponse:
    context = _review_context(brief)
    return JsonResponse(
        {
            "ok": True,
            "left_html": render_to_string("partials/review_left.html", context, request=request),
            "right_html": render_to_string("partials/review_right.html", context, request=request),
            "score_percent": context["score"]["percent"],
            "remaining_open": context["score"]["remaining_open"],
            "toast": toast,
        }
    )


@ensure_csrf_cookie
def review(request, brief_id):
    brief = _owned_brief(request, brief_id)
    return render(request, "review.html", _review_context(brief))


# --- Point actions -----------------------------------------------------------
@require_POST
def add_point(request, brief_id):
    brief = _owned_brief(request, brief_id)
    data = _payload(request)
    if data is None:
        return _json_error("Bad request.")
    category = " ".join(str(data.get("category") or "").split())[:90]
    value = " ".join(str(data.get("value") or "").split())[:600]
    if not category:
        return _json_error("Add a point name first.", fields={"category": "Required."})
    with transaction.atomic():
        last = brief.points.order_by("-order").first()
        order = (last.order if last else 0) + 1
        point = models.Point.objects.create(
            brief=brief,
            category=category,
            value=value,
            status=models.Point.STATUS_UNCLEAR,
            ai_status=models.Point.STATUS_UNCLEAR,
            reason="You added this point. It stays unclear until the client agrees.",
            priority=3,
            order=order,
        )
        models.Question.objects.create(
            brief=brief,
            point=point,
            text=f"Could you confirm the details for \u201c{category}\u201d?",
            order=questions.next_order(brief),
            is_custom=False,
        )
        _record(
            point,
            old_value="",
            new_value=point.display_name,
            old_status="",
            new_status=point.effective_label,
            actor="user",
        )
    _after_change(brief)
    return _review_payload(request, brief, "Point added")


@require_POST
def update_point(request, brief_id, point_id):
    brief = _owned_brief(request, brief_id)
    point = _owned_point(brief, point_id)
    data = _payload(request)
    if data is None:
        return _json_error("Bad request.")
    category = " ".join(str(data.get("category") or "").split())[:90]
    value = " ".join(str(data.get("value") or "").split())[:600]
    if not category:
        return _json_error("Add a point name first.", fields={"category": "Required."})
    confirmed = bool(data.get("confirmed"))
    changed = category != point.category or value != point.value
    if not changed and not (confirmed and point.status != models.Point.STATUS_CONFIRMED):
        return _review_payload(request, brief)

    old_value = point.display_name
    old_status = point.effective_label
    now = timezone.now()
    with transaction.atomic():
        point.category = category
        point.value = value
        if confirmed:
            point.quote = ""
            point.quote_start = None
            point.quote_end = None
            point.answer = value or category
            point.answer_source = models.Point.SOURCE_CLIENT
            point.answer_at = now
            point.status = models.Point.STATUS_CONFIRMED
            actor = models.Point.SOURCE_CLIENT
        else:
            point.quote = ""
            point.quote_start = None
            point.quote_end = None
            point.answer = ""
            point.answer_source = ""
            point.answer_at = None
            point.status = models.Point.STATUS_UNCLEAR
            actor = models.Point.SOURCE_USER
        point.save()
        _record(
            point,
            old_value=old_value,
            new_value=point.display_name,
            old_status=old_status,
            new_status=point.effective_label,
            actor=actor,
        )
    _after_change(brief)
    return _review_payload(request, brief, "Point updated")


def _choice_label(point, choice: str) -> str:
    choice = (choice or "").strip()
    if not choice:
        return ""
    if choice.isdigit():
        index = int(choice)
        if 0 <= index < len(point.choices or []):
            return (point.choices[index].get("label") or "").strip()
        return ""
    for item in point.choices or []:
        if (item.get("label") or "").strip().lower() == choice.lower():
            return (item.get("label") or "").strip()
    return ""


def _choice_detail_text(point, choice: str) -> str:
    """The picked option with its description and effect, for a suggestion text."""
    choice = (choice or "").strip()
    item = None
    if choice.isdigit():
        index = int(choice)
        if 0 <= index < len(point.choices or []):
            item = point.choices[index]
    else:
        for candidate in point.choices or []:
            if (candidate.get("label") or "").strip().lower() == choice.lower():
                item = candidate
                break
    if not item:
        return ""
    label = (item.get("label") or "").strip()
    extra = " ".join(
        part for part in ((item.get("description") or "").strip(), (item.get("effect") or "").strip()) if part
    )
    return f"{label} \u2014 {extra}" if extra else label


def _apply_answer(brief, point, text: str, mode: str):
    old_status = point.effective_label
    old_value = point.answer or ""
    now = timezone.now()
    with transaction.atomic():
        if mode == "client":
            if export._is_request_only_answer(text):
                # Action options like "Provide Links" are not answers; keep open.
                models.Proposal.objects.create(point=point, text=text, agreed=False)
                _record(
                    point,
                    old_value=old_value,
                    new_value=text,
                    old_status=old_status,
                    new_status=point.effective_label,
                    actor=models.Point.SOURCE_USER,
                )
                return
            point.answer = text
            point.answer_source = models.Point.SOURCE_CLIENT
            point.answer_at = now
            point.status = models.Point.STATUS_CONFIRMED
            point.save()
            _record(
                point,
                old_value=old_value,
                new_value=text,
                old_status=old_status,
                new_status=point.effective_label,
                actor=models.Point.SOURCE_CLIENT,
            )
            return
        # A suggestion stays a proposal: it never raises the score by itself.
        if point.answer_source == models.Point.SOURCE_CLIENT:
            point.answer = ""
            point.answer_source = ""
            point.answer_at = None
            point.restore_status()
            point.save()
        models.Proposal.objects.create(point=point, text=text, agreed=False)
        _record(
            point,
            old_value=old_value,
            new_value=text,
            old_status=old_status,
            new_status=point.effective_label,
            actor=models.Point.SOURCE_USER,
        )


def _next_open_point(brief, point):
    """The next open point in question order after the current one, or None."""
    ordered = questions.ordered_open_points(brief)
    for candidate in ordered:
        if candidate.order > point.order:
            return candidate
    return None


@require_POST
def answer_point(request, brief_id, point_id):
    brief = _owned_brief(request, brief_id)
    point = _owned_point(brief, point_id)
    is_json = "application/json" in (request.content_type or "")
    data = _payload(request)
    if data is None:
        return _json_error("Bad request.")

    if not is_json:
        choice = str(data.get("choice") or "").strip()
        own = str(data.get("answer_text") or "").strip()
        mode = str(data.get("mode") or "").strip()
        if choice == "no_references" and _is_references_category(point.category):
            _apply_answer(brief, point, NO_REFERENCES_VALUE, models.Point.SOURCE_CLIENT)
            _after_change(brief)
            nxt = _next_open_point(brief, point)
            base = reverse("briefs:clarify", args=[brief.id])
            return redirect(f"{base}?point={nxt.id}" if nxt else base)
        if choice == "not_decided" and _allows_not_decided(point.category):
            _apply_answer(brief, point, NOT_DECIDED_VALUE, models.Point.SOURCE_CLIENT)
            _after_change(brief)
            nxt = _next_open_point(brief, point)
            base = reverse("briefs:clarify", args=[brief.id])
            return redirect(f"{base}?point={nxt.id}" if nxt else base)
        if choice == "not_sure":
            old_status = point.effective_label
            with transaction.atomic():
                point.answer = ""
                point.answer_source = ""
                point.answer_at = None
                point.status = models.Point.STATUS_UNCLEAR
                point.save()
                _record(
                    point,
                    old_value="",
                    new_value="Not sure",
                    old_status=old_status,
                    new_status="Unclear",
                    actor=models.Point.SOURCE_CLIENT,
                )
            _after_change(brief)
            nxt = _next_open_point(brief, point)
            base = reverse("briefs:clarify", args=[brief.id])
            return redirect(f"{base}?point={nxt.id}" if nxt else base)
        text = own or _choice_label(point, choice)
        error = None
        if not text:
            error = "Choose a card or type your own answer."
        elif len(text) > 600:
            error = "Keep the answer under 600 characters."
        elif mode not in ("client", "user"):
            error = "Tell us who gave this answer: the client or your suggestion."
        if error:
            request.session["clarify_error"] = {
                "point": str(point.id),
                "message": error,
                "answer": own,
                "choice": choice,
                "mode": mode,
            }
            base = reverse("briefs:clarify", args=[brief.id])
            return redirect(f"{base}?point={point.id}")
        _apply_answer(brief, point, text, mode)
        _after_change(brief)
        nxt = _next_open_point(brief, point)
        base = reverse("briefs:clarify", args=[brief.id])
        return redirect(f"{base}?point={nxt.id}" if nxt else base)

    action = str(data.get("action") or "save")
    if action == "remove":
        old_status = point.effective_label
        old_value = point.answer or ""
        with transaction.atomic():
            point.answer = ""
            point.answer_source = ""
            point.answer_at = None
            point.restore_status()
            point.save()
            _record(
                point,
                old_value=old_value,
                new_value="",
                old_status=old_status,
                new_status=point.effective_label,
                actor=models.Point.SOURCE_USER,
            )
        _after_change(brief)
        return _review_payload(request, brief, "Answer removed")

    choice = str(data.get("choice") or "").strip()
    own = str(data.get("answer_text") or "").strip()
    mode = str(data.get("mode") or "").strip()
    text = own or _choice_label(point, choice)
    if not text:
        return _json_error("Choose a card or type your own answer.")
    if len(text) > 600:
        return _json_error("Keep the answer under 600 characters.")
    if mode not in ("client", "user"):
        return _json_error("Tell us who gave this answer: the client or your suggestion.")
    source = data.get("from")
    if source in ("question-option", "question-own") and point.status == models.Point.STATUS_UNCLEAR:
        # An Unclear point stays Unclear. The pick is saved as a suggestion only.
        suggestion = text if own else (_choice_detail_text(point, choice) or text)
        suggestion = suggestion[:600]
        old_status = point.effective_label
        with transaction.atomic():
            exists = point.proposals.filter(agreed=False, text=suggestion).exists()
            if not exists:
                models.Proposal.objects.create(point=point, text=suggestion, agreed=False)
                _record(
                    point,
                    old_value=point.answer or "",
                    new_value=suggestion,
                    old_status=old_status,
                    new_status=point.effective_label,
                    actor=models.Point.SOURCE_USER,
                )
        _after_change(brief)
        return _review_payload(request, brief, "Suggestion saved. This point stays Unclear.")
    _apply_answer(brief, point, text, mode)
    _after_change(brief)
    if source == "question-option":
        toast = "Option applied to the brief"
    elif source == "question-own":
        toast = "Answer added to the brief"
    else:
        toast = "Answer saved"
    return _review_payload(request, brief, toast)


@require_POST
def propose(request, brief_id, point_id):
    brief = _owned_brief(request, brief_id)
    point = _owned_point(brief, point_id)
    data = _payload(request)
    if data is None:
        return _json_error("Bad request.")
    action = str(data.get("action") or "add")

    if action == "add":
        text = " ".join(str(data.get("text") or "").split())[:600]
        if not text:
            return _json_error("Type your suggestion first.")
        old_status = point.effective_label
        with transaction.atomic():
            models.Proposal.objects.create(point=point, text=text, agreed=False)
            _record(
                point,
                old_value="",
                new_value=text,
                old_status=old_status,
                new_status=point.effective_label,
                actor=models.Point.SOURCE_USER,
            )
        _after_change(brief)
        return _review_payload(request, brief, "Suggestion saved")

    if action == "remove":
        proposal = point.proposals.filter(pk=data.get("proposal_id")).first() if data.get("proposal_id") else None
        if proposal is None:
            return _json_error("Proposal not found.", 404)
        old_status = point.effective_label
        text = proposal.text
        with transaction.atomic():
            was_agreed = proposal.agreed
            proposal.delete()
            if was_agreed:
                if point.answer == text and point.answer_source == models.Point.SOURCE_CLIENT:
                    point.answer = ""
                    point.answer_source = ""
                    point.answer_at = None
                point.restore_status()
                point.save()
            _record(
                point,
                old_value=text,
                new_value="",
                old_status=old_status,
                new_status=point.effective_label,
                actor=models.Point.SOURCE_USER,
            )
        _after_change(brief)
        return _review_payload(request, brief, "Proposal removed")
    return _json_error("Unknown action.")


@require_POST
def agree(request, brief_id, point_id):
    brief = _owned_brief(request, brief_id)
    point = _owned_point(brief, point_id)
    data = _payload(request)
    if data is None:
        return _json_error("Bad request.")
    action = str(data.get("action") or "agree")
    proposal = point.proposals.filter(pk=data.get("proposal_id")).first() if data.get("proposal_id") else None
    if proposal is None:
        return _json_error("Proposal not found.", 404)

    old_status = point.effective_label
    now = timezone.now()
    with transaction.atomic():
        if action == "agree":
            proposal.agreed = True
            proposal.agreed_at = now
            proposal.save()
            point.answer = proposal.text
            point.answer_source = models.Point.SOURCE_CLIENT
            point.answer_at = now
            point.status = models.Point.STATUS_CONFIRMED
            point.save()
            _record(
                point,
                old_value="",
                new_value=proposal.text,
                old_status=old_status,
                new_status=point.effective_label,
                actor=models.Point.SOURCE_CLIENT,
            )
            toast = "Client agreement recorded"
        else:
            proposal.agreed = False
            proposal.agreed_at = None
            proposal.save()
            if point.answer == proposal.text and point.answer_source == models.Point.SOURCE_CLIENT:
                point.answer = ""
                point.answer_source = ""
                point.answer_at = None
            point.restore_status()
            point.save()
            _record(
                point,
                old_value=proposal.text,
                new_value="",
                old_status=old_status,
                new_status=point.effective_label,
                actor=models.Point.SOURCE_USER,
            )
            toast = "Agreement removed"
    _after_change(brief)
    return _review_payload(request, brief, toast)


@require_POST
def not_applicable(request, brief_id, point_id):
    brief = _owned_brief(request, brief_id)
    point = _owned_point(brief, point_id)
    data = _payload(request)
    if data is None:
        return _json_error("Bad request.")
    action = str(data.get("action") or "set")
    old_status = point.effective_label
    with transaction.atomic():
        if action == "undo":
            point.restore_status()
        else:
            point.status = models.Point.STATUS_NA
        point.save()
        _record(
            point,
            old_value=point.display_name,
            new_value=point.display_name,
            old_status=old_status,
            new_status=point.effective_label,
            actor=models.Point.SOURCE_USER,
        )
    _after_change(brief)
    return _review_payload(request, brief, "Point restored" if action == "undo" else "Marked not applicable")


@require_POST
def delete_point(request, brief_id, point_id):
    brief = _owned_brief(request, brief_id)
    point = _owned_point(brief, point_id)
    point.delete()
    _after_change(brief)
    return _review_payload(request, brief, "Point removed")


# --- Questions and links -----------------------------------------------------
@require_POST
def questions_view(request, brief_id):
    brief = _owned_brief(request, brief_id)
    data = _payload(request)
    if data is None:
        return _json_error("Bad request.")
    action = str(data.get("action") or "add")

    if action == "add":
        text = " ".join(str(data.get("text") or "").split())[:320]
        if not text:
            return _json_error("Type a question first.")
        with transaction.atomic():
            models.Question.objects.create(
                brief=brief, point=None, text=text, order=questions.next_order(brief), is_custom=True
            )
        _after_change(brief)
        return _review_payload(request, brief, "Question added")

    question = brief.questions.filter(pk=data.get("id")).first() if data.get("id") else None
    if question is None:
        return _json_error("Question not found.", 404)

    if action == "update":
        text = " ".join(str(data.get("text") or "").split())[:320]
        if not text:
            return _json_error("The question cannot be empty.")
        question.text = text
        question.save(update_fields=["text"])
        _after_change(brief)
        return _review_payload(request, brief, "Question updated")

    if action == "move":
        visible = questions.visible_questions(brief)
        ids = [item.id for item in visible]
        if question.id in ids:
            index = ids.index(question.id)
            swap = index - 1 if data.get("direction") == "up" else index + 1
            if 0 <= swap < len(visible):
                visible[index], visible[swap] = visible[swap], visible[index]
            for position, item in enumerate(visible, start=1):
                models.Question.objects.filter(pk=item.id).update(order=position)
        _after_change(brief)
        return _review_payload(request, brief)

    if action == "delete":
        question.delete()
        _after_change(brief)
        return _review_payload(request, brief, "Question removed")
    return _json_error("Unknown action.")


@require_POST
def links_view(request, brief_id):
    brief = _owned_brief(request, brief_id)
    data = _payload(request)
    if data is None:
        return _json_error("Bad request.")
    url = str(data.get("url") or "").strip()
    note = " ".join(str(data.get("note") or "").split())[:240]
    if not forms.is_valid_http_url(url):
        return _json_error(
            "Add a full link that starts with http:// or https://.", fields={"url": "Not a valid link."}
        )
    if brief.links.count() >= settings.MAX_REFERENCE_LINKS:
        return _json_error(f"Add up to {settings.MAX_REFERENCE_LINKS} reference links.")
    point = None
    if data.get("point_id"):
        point = brief.points.filter(pk=data.get("point_id")).first()
        if point is None:
            return _json_error("Point not found.", 404)
    models.ReferenceLink.objects.create(brief=brief, point=point, url=url, note=note)
    _after_change(brief)
    if data.get("from") == "clarify" and point is not None:
        links = [link for link in brief.links.all() if link.point_id == point.id or link.point_id is None]
        html = render_to_string(
            "partials/clarify_links.html", {"links": links, "point_id": str(point.id)}, request=request
        )
        return JsonResponse({"ok": True, "message": "Reference link added", "html": html})
    return _review_payload(request, brief, "Reference link added")


# --- Brief actions -----------------------------------------------------------
@require_POST
def reanalyze(request, brief_id):
    brief = _owned_brief(request, brief_id)
    data = _payload(request)
    if data is None:
        return _json_error("Bad request.")
    text = str(data.get("request") or "").strip()
    if len(text) < 10:
        return _json_error("The request needs at least 10 characters. Your old points are kept.")
    if len(text) > 5000:
        return _json_error("Keep the request under 5,000 characters. Your old points are kept.")
    if not _allow_analysis(request, brief.owner_id):
        return _json_error("The analysis limit is reached. Try again later.", 429, code="rate_limit")
    try:
        clean, _findings = analysis.run_analysis(text, brief.project_type)
    except demo.DemoScopeError as exc:
        return _json_error(exc.user_message, 502, code=exc.code)
    except gemini.AnalysisError as exc:
        return _json_error(exc.user_message, 502, code=exc.code)
    analysis.replace_analysis(brief, clean, text)
    toast = "Basic analysis used (AI unavailable)" if clean.get("fallback") else "Request updated and analysed"
    return _review_payload(request, brief, toast)


@require_POST
def save_brief(request, brief_id):
    brief = _owned_brief(request, brief_id)
    data = _payload(request)
    if data is None:
        return _json_error("Bad request.")
    action = str(data.get("action") or "")

    if action == "use_latest":
        key = str(data.get("key") or "")
        section = brief.sections.filter(key=key).first()
        if section is None or section.is_custom:
            return _json_error("Section not found.", 404)
        briefgen.use_latest(brief, key)
        section.refresh_from_db()
        html = render_to_string(
            "partials/editor_section.html", {"section": _section_ctx(section), "brief": brief}, request=request
        )
        return JsonResponse({"ok": True, "message": "Section updated from the review", "section_html": html})

    sections = data.get("sections")
    if sections is not None:
        if not isinstance(sections, list):
            return _json_error("Bad request.")
        briefgen.save_sections(brief, sections[:60])
    brief.state = models.Brief.STATE_SAVED if data.get("state", "saved") == "saved" else models.Brief.STATE_DRAFT
    brief.save()
    return JsonResponse({"ok": True, "message": "Saved", "state": brief.state_label})


@require_POST
def rename_brief(request, brief_id):
    brief = _owned_brief(request, brief_id)
    data = _payload(request)
    if data is None:
        return _json_error("Bad request.")
    title = " ".join(str(data.get("title") or "").split())
    if not title:
        return _json_error("Type a title first.")
    if len(title) > 120:
        return _json_error("Keep the title under 120 characters.")
    brief.title = title
    brief.save(update_fields=["title", "updated_at"])
    return JsonResponse({"ok": True, "message": "Brief renamed", "title": title})


@require_POST
def duplicate_brief(request, brief_id):
    brief = _owned_brief(request, brief_id)
    with transaction.atomic():
        copy = models.Brief.objects.create(
            owner_id=brief.owner_id,
            title=f"Copy of {brief.title}"[:160],
            project_type=brief.project_type,
            original_request=brief.original_request,
            overview=brief.overview,
            state=brief.state,
            analysis_source=brief.analysis_source,
        )
        point_map = {}
        for point in brief.points.all():
            new_point = models.Point.objects.create(
                brief=copy,
                category=point.category,
                value=point.value,
                status=point.status,
                ai_status=point.ai_status,
                quote=point.quote,
                quote_start=point.quote_start,
                quote_end=point.quote_end,
                reason=point.reason,
                priority=point.priority,
                choices=point.choices,
                answer=point.answer,
                answer_source=point.answer_source,
                answer_at=point.answer_at,
                order=point.order,
            )
            point_map[point.id] = new_point
            for proposal in point.proposals.all():
                models.Proposal.objects.create(
                    point=new_point, text=proposal.text, agreed=proposal.agreed, agreed_at=proposal.agreed_at
                )
            for change in point.changes.all():
                models.Change.objects.create(
                    point=new_point,
                    old_value=change.old_value,
                    new_value=change.new_value,
                    old_status=change.old_status,
                    new_status=change.new_status,
                    actor=change.actor,
                )
        for question in brief.questions.all():
            models.Question.objects.create(
                brief=copy,
                point=point_map.get(question.point_id) if question.point_id else None,
                text=question.text,
                order=question.order,
                is_custom=question.is_custom,
            )
        for link in brief.links.all():
            models.ReferenceLink.objects.create(
                brief=copy,
                point=point_map.get(link.point_id) if link.point_id else None,
                url=link.url,
                note=link.note,
            )
        for template in brief.ui_templates.all():
            with template.file.open("rb") as handle:
                models.UiTemplate.objects.create(
                    brief=copy,
                    file=ContentFile(handle.read(), name=os.path.basename(template.file.name)),
                    kind=template.kind,
                    caption=template.caption,
                    original_name=template.original_name,
                )
        for section in brief.sections.all():
            models.Section.objects.create(
                brief=copy,
                key=section.key,
                title=section.title,
                content=section.content,
                auto_content=section.auto_content,
                is_edited=section.is_edited,
                review_changed=section.review_changed,
                order=section.order,
            )
    return JsonResponse(
        {"ok": True, "message": "Brief duplicated", "redirect": reverse("briefs:my_briefs")}
    )


@require_POST
def delete_brief(request, brief_id):
    brief = _owned_brief(request, brief_id)
    brief.delete()
    return JsonResponse({"ok": True, "message": "Deleted", "redirect": reverse("briefs:my_briefs")})


@require_POST
def export_pdf(request, brief_id):
    brief = _owned_brief(request, brief_id)
    data = _payload(request)
    if data is None:
        return _json_error("Bad request.")
    analysis.ensure_core_items(brief)
    points = list(brief.points.prefetch_related("proposals"))
    score = scoring.compute_score(points)
    remaining = score["remaining_open"]
    if remaining > 0:
        noun = "item" if remaining == 1 else "items"
        return _json_error(
            f"Answer {remaining} more {noun} to export",
            status=403,
            code="checklist_incomplete",
        )
    try:
        pdf_bytes, filename = export.render_brief_pdf(
            brief, data.get("sections"), score=score
        )
    except Exception:  # noqa: BLE001 - never show a stack trace to the user
        logger.exception("PDF export failed")
        return _json_error("The PDF could not be created. Try again.", 500)
    response = HttpResponse(pdf_bytes, content_type="application/pdf")
    response["Content-Disposition"] = f'attachment; filename="{filename}"'
    response["Cache-Control"] = "no-store"
    return response


# --- Clarification -----------------------------------------------------------
@ensure_csrf_cookie
def clarify(request, brief_id):
    brief = _owned_brief(request, brief_id)
    analysis.ensure_core_items(brief)
    points = list(brief.points.prefetch_related("proposals", "links"))
    open_points = questions.ordered_open_points(brief)
    message = None
    draft = {"answer": "", "choice": "", "mode": ""}
    error = request.session.pop("clarify_error", None)
    if error and error.get("point") == str(request.GET.get("point") or ""):
        message = error.get("message")
        draft = {
            "answer": error.get("answer", ""),
            "choice": error.get("choice", ""),
            "mode": error.get("mode", ""),
        }

    done = request.GET.get("done") == "1"
    current = None
    if not done:
        point_id = request.GET.get("point")
        if point_id:
            current = next((point for point in open_points if str(point.id) == point_id), None)
        if current is None and open_points:
            current = open_points[0]

    if current is None:
        return render(
            request,
            "clarify.html",
            {
                "brief": brief,
                "summary": True,
                "open_points": [_point_row(point) for point in open_points],
                "score": scoring.compute_score(points),
            },
        )

    index = open_points.index(current)
    choices = []
    for position, choice in enumerate(current.choices or []):
        choices.append(
            {
                "index": position,
                "label": choice.get("label") or "",
                "description": choice.get("description") or "",
                "effect": choice.get("effect") or "",
            }
        )
    links = [link for link in brief.links.all() if link.point_id == current.id or link.point_id is None]
    vague_source_parts = [current.quote, current.value]
    if (current.category or "").strip().lower() in clarify_choices._LOOK_CATEGORY_NAMES or current.category in rules.VAGUE_CATEGORIES:
        vague_source_parts.append(current.category)
    vague_hits = rules.find_vague_words(" ".join(part for part in vague_source_parts if part))
    cat_low = (current.category or "").strip().lower()
    is_non_look = clarify_choices._is_non_look_category(cat_low)
    allow_vague_cost = cat_low == "cost" and bool(vague_hits)
    if (
        not vague_hits
        and current.status == models.Point.STATUS_UNCLEAR
        and current.quote_verified
        and (current.value or "").strip()
        and (current.value or "").strip().lower() == (current.quote or "").strip().lower()
        and current.category in rules.VAGUE_CATEGORIES
        and (not is_non_look or cat_low == "cost")
    ):
        vague_words = [current.value.strip().lower()]
    else:
        vague_words = (
            []
            if (is_non_look and not allow_vague_cost)
            else sorted({hit["word"].lower() for hit in vague_hits})
        )
    question_text = questions.plain_question(brief, current)
    choice_bundle = clarify_choices.build_choices(brief, current, vague_words, question_text)
    if choice_bundle["has_choices"]:
        new_stored = [
            {
                "label": opt["label"],
                "description": opt["see"],
                "effect": f"Best if {opt['best_if']} Trade-off: {opt['tradeoff']}",
            }
            for opt in choice_bundle["choices"]
        ]
        if current.choices != new_stored:
            current.choices = new_stored
            current.save(update_fields=["choices"])
        smart_choices = choice_bundle["choices"]
        display_choices = smart_choices
        show_collages = False
    elif choice_bundle.get("hide_choices") and vague_words:
        # AI unavailable or word unknown: do not invent options — show question, My own answer, Not sure.
        smart_choices = []
        display_choices = []
        show_collages = False
    else:
        smart_choices = []
        # Strip any leaked visual style palette choices saved earlier on non-look points.
        if is_non_look:
            display_choices = clarify_choices.strip_leaked_style_choices(choices)
            cleaned_db_choices = clarify_choices.strip_leaked_style_choices(current.choices or [])
            if cleaned_db_choices != (current.choices or []):
                current.choices = cleaned_db_choices
                current.save(update_fields=["choices"])
            show_collages = False
        else:
            display_choices = choices
            show_collages = bool(vague_words and choices)
    context = {
        "brief": brief,
        "summary": False,
        "point": current,
        "vague_words": vague_words,
        "smart_choices": smart_choices,
        "smart_word_type": choice_bundle["word_type"],
        "smart_business": choice_bundle["business"],
        "smart_budget": choice_bundle["budget"],
        "is_modern_style": False,
        "show_template_upload": bool(vague_words),
        "show_suggestion_collages": show_collages,
        "templates_for_point": list(current.ui_templates.all()),
        "point_label": current.effective_label,
        "open_points": [_point_row(point) for point in open_points],
        "position": index + 1,
        "total": len(open_points),
        "progress_pct": round(100 * (index + 1) / len(open_points)),
        "prev_point": open_points[index - 1] if index > 0 else None,
        "next_point": open_points[index + 1] if index < len(open_points) - 1 else None,
        "question_text": question_text,
        "choices": display_choices,
        "links": links,
        "allow_not_decided": _allows_not_decided(current.category),
        "allow_no_references": _is_references_category(current.category),
        "no_references_value": NO_REFERENCES_VALUE,
        "not_decided_value": NOT_DECIDED_VALUE,
        "draft": draft,
        "error_message": message,
        "max_links": settings.MAX_REFERENCE_LINKS,
    }
    return render(request, "clarify.html", context)


@require_POST
def suggestion_image(request, brief_id, point_id, choice_index):
    brief = _owned_brief(request, brief_id)
    point = _owned_point(brief, point_id)
    choices = point.choices or []
    if choice_index < 0 or choice_index >= len(choices):
        return _json_error("Suggestion not found.", 404)
    choice = choices[choice_index]
    vague_source_parts = [point.quote, point.value]
    if (point.category or "").strip().lower() in clarify_choices._LOOK_CATEGORY_NAMES or point.category in rules.VAGUE_CATEGORIES:
        vague_source_parts.append(point.category)
    vague_hits = rules.find_vague_words(" ".join(part for part in vague_source_parts if part))
    if (
        not vague_hits
        and point.status == models.Point.STATUS_UNCLEAR
        and point.quote_verified
        and (point.value or "").strip()
        and (point.value or "").strip().lower() == (point.quote or "").strip().lower()
        and point.category in rules.VAGUE_CATEGORIES
        and not clarify_choices._is_non_look_category(point.category)
    ):
        vague_words = [point.value.strip().lower()]
    else:
        vague_words = (
            []
            if clarify_choices._is_non_look_category(point.category)
            else sorted({hit["word"].lower() for hit in vague_hits})
        )
    cached = image_gen.find_cached_file(brief.id, point.id, choice_index) is not None
    try:
        _path, source = image_gen.generate_or_get_collage(brief, point, choice_index, choice, vague_words)
    except image_gen.ImageGenError as exc:
        return _json_error(exc.user_message, status=exc.status, code=exc.code)
    url = reverse("briefs:suggestion_image_file", args=[brief.id, point.id, choice_index])
    return JsonResponse({"ok": True, "url": url, "cached": cached, "source": source})


@require_GET
def suggestion_image_file(request, brief_id, point_id, choice_index):
    brief = _owned_brief(request, brief_id)
    point = _owned_point(brief, point_id)
    path = image_gen.find_cached_file(brief.id, point.id, choice_index)
    if path is None:
        raise Http404("Suggestion image not found")
    response = FileResponse(open(path, "rb"), content_type=image_gen.guess_mime(path))
    response["Cache-Control"] = "private, max-age=3600"
    return response


# --- Editor ------------------------------------------------------------------
def _section_ctx(section: models.Section, suggestions: list[dict] | None = None) -> dict:
    items = []
    for item in section.items:
        if isinstance(item, dict):
            raw_text = item.get("text") or ""
            items.append({
                "text": briefgen.strip_heading_prefix(section.title, raw_text),
                "done_when": item.get("done_when") or "",
            })
        elif item:
            items.append({
                "text": briefgen.strip_heading_prefix(section.title, str(item)),
                "done_when": "",
            })
    return {
        "key": section.key,
        "title": section.title,
        "items": items,
        "is_edited": section.is_edited,
        "review_changed": section.review_changed,
        "is_custom": section.is_custom,
        "suggestions": suggestions or [],
    }


@ensure_csrf_cookie
def editor(request, brief_id):
    brief = _owned_brief(request, brief_id)
    analysis.ensure_core_items(brief)
    points = list(brief.points.prefetch_related("proposals"))
    suggestions_by_key: dict[str, list[dict]] = {}
    for pt in points:
        if pt.status not in (models.Point.STATUS_UNCLEAR, models.Point.STATUS_MISSING):
            continue
        pending = pt.pending_proposals()
        if not pending:
            continue
        target_key = briefgen.section_for(pt.category)
        for pr in pending:
            text = (pr.text or "").strip()
            if text:
                suggestions_by_key.setdefault(target_key, []).append({
                    "point_id": pt.id,
                    "proposal_id": pr.id,
                    "category": pt.category,
                    "text": briefgen.strip_heading_prefix(pt.category, text),
                })
    sections = [_section_ctx(section, suggestions_by_key.get(section.key, [])) for section in brief.sections.all()]
    visible = questions.visible_questions(brief)
    return render(
        request,
        "editor.html",
        {
            "brief": brief,
            "score": scoring.compute_score(points),
            "sections": sections,
            "clarifications": briefgen.clarified_items(brief),
            "ui_templates": list(brief.ui_templates.all()),
            "max_ui_templates": settings.MAX_UI_TEMPLATES,
            "question_texts": [question.text for question in visible],
        },
    )


# --- UI templates (images and videos) ----------------------------------------
IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".webp", ".gif"}
VIDEO_EXTS = {".mp4", ".webm", ".mov", ".m4v", ".ogv"}


def _ui_templates_payload(request, brief, message="", point=None):
    html = render_to_string(
        "partials/ui_templates_list.html",
        {"brief": brief, "ui_templates": list(brief.ui_templates.all())},
        request=request,
    )
    payload = {"ok": True, "message": message, "html": html}
    if point is not None:
        payload["clarify_html"] = render_to_string(
            "partials/clarify_templates.html",
            {"brief": brief, "templates_for_point": list(point.ui_templates.all())},
            request=request,
        )
    return JsonResponse(payload)


@require_POST
def ui_templates_view(request, brief_id):
    brief = _owned_brief(request, brief_id)
    action = str(request.POST.get("action") or "upload")
    point = None
    if request.POST.get("point_id"):
        point = brief.points.filter(pk=request.POST.get("point_id")).first()
        if point is None:
            return _json_error("Point not found.", 404)
    if action == "delete":
        item = brief.ui_templates.filter(pk=request.POST.get("id")).first()
        if item is None:
            return _json_error("Template not found.", 404)
        deleted_kind = item.kind
        item.delete()
        if deleted_kind == models.UiTemplate.KIND_IMAGE:
            still_has_image = brief.ui_templates.filter(kind=models.UiTemplate.KIND_IMAGE).exists()
            still_has_link = brief.links.exists()
            if not still_has_image and not still_has_link:
                for ref_pt in brief.points.all():
                    if _is_references_category(ref_pt.category) and (ref_pt.answer or "").startswith("Uploaded reference image:"):
                        ref_pt.answer = ""
                        ref_pt.answer_source = ""
                        ref_pt.answer_at = None
                        ref_pt.status = models.Point.STATUS_MISSING
                        ref_pt.save(update_fields=["answer", "answer_source", "answer_at", "status"])
                        _after_change(brief)
        return _ui_templates_payload(request, brief, "Template removed", point=point)

    upload = request.FILES.get("file")
    if upload is None:
        return _json_error("Choose an image or a video first.")
    name = upload.name or ""
    ext = os.path.splitext(name)[1].lower()
    if ext in IMAGE_EXTS:
        kind = models.UiTemplate.KIND_IMAGE
    elif ext in VIDEO_EXTS:
        kind = models.UiTemplate.KIND_VIDEO
    else:
        return _json_error("Add a JPG, PNG, WEBP or GIF image, or an MP4, WEBM or MOV video.")
    if brief.ui_templates.count() >= settings.MAX_UI_TEMPLATES:
        return _json_error(f"Add up to {settings.MAX_UI_TEMPLATES} UI templates.")
    limit_mb = settings.MAX_IMAGE_UPLOAD_MB if kind == models.UiTemplate.KIND_IMAGE else settings.MAX_VIDEO_UPLOAD_MB
    if upload.size > limit_mb * 1024 * 1024:
        return _json_error(f"The file is too large. Keep it under {limit_mb} MB.")
    if kind == models.UiTemplate.KIND_IMAGE:
        try:
            from PIL import Image

            image = Image.open(upload)
            image.verify()
        except Exception:  # noqa: BLE001 - unreadable image data
            return _json_error("This image cannot be read. Try a JPG, PNG, WEBP or GIF file.")
        upload.seek(0)
    caption = " ".join(str(request.POST.get("caption") or "").split())[:160]
    models.UiTemplate.objects.create(
        brief=brief, point=point, file=upload, kind=kind, caption=caption, original_name=name[:255]
    )
    if kind == models.UiTemplate.KIND_IMAGE:
        ref_pt = point if (point is not None and _is_references_category(point.category)) else next(
            (p for p in brief.points.all() if _is_references_category(p.category) and p.status != models.Point.STATUS_CONFIRMED),
            None,
        )
        if ref_pt is not None:
            _apply_answer(brief, ref_pt, f"Uploaded reference image: {name[:200]}", models.Point.SOURCE_CLIENT)
            _after_change(brief)
    return _ui_templates_payload(request, brief, "Template added", point=point)


def ui_template_file(request, brief_id, template_id):
    brief = _owned_brief(request, brief_id)
    item = brief.ui_templates.filter(pk=template_id).first()
    if item is None:
        raise Http404("Template not found")
    try:
        path = item.file.path
        size = os.path.getsize(path)
    except (OSError, ValueError):
        raise Http404("Template file not found")
    content_type = mimetypes.guess_type(item.file.name)[0] or "application/octet-stream"
    range_header = request.META.get("HTTP_RANGE") or ""
    if range_header.startswith("bytes=") and size > 0:
        spec = range_header[6:].split(",")[0].strip()
        start_s, _, end_s = spec.partition("-")
        try:
            if start_s:
                start = int(start_s)
                end = int(end_s) if end_s else size - 1
            else:
                start = max(0, size - int(end_s))
                end = size - 1
        except ValueError:
            start, end = 0, -1
        end = min(end, size - 1)
        if start < 0 or start > end:
            response = HttpResponse(status=416)
            response["Content-Range"] = f"bytes */{size}"
            return response
        with open(path, "rb") as handle:
            handle.seek(start)
            data = handle.read(end - start + 1)
        response = HttpResponse(data, status=206, content_type=content_type)
        response["Content-Range"] = f"bytes {start}-{end}/{size}"
        response["Content-Length"] = str(len(data))
    else:
        response = FileResponse(open(path, "rb"), content_type=content_type)
        response["Content-Length"] = str(size)
    response["Accept-Ranges"] = "bytes"
    response["Content-Disposition"] = f'inline; filename="{os.path.basename(item.file.name)}"'
    response["Cache-Control"] = "private, max-age=3600"
    return response


# --- Dual UI Theme Switcher --------------------------------------------------
@require_POST
def set_ui_theme(request):
    """Toggle between Classic (Warm Sunset) and Editorial (Obsidian/Copper) UI."""
    current = request.session.get("briefready_ui", "editorial")
    requested = (request.POST.get("theme") or "").strip().lower()
    if requested not in ("classic", "editorial"):
        requested = "editorial" if current == "classic" else "classic"
    request.session["briefready_ui"] = requested
    if "application/json" in (request.META.get("HTTP_ACCEPT") or ""):
        return JsonResponse({"ok": True, "theme": requested})
    next_url = (request.POST.get("next") or request.META.get("HTTP_REFERER") or "").strip()
    if next_url.startswith("/") and not next_url.startswith("//"):
        return redirect(next_url)
    return redirect("briefs:landing")
