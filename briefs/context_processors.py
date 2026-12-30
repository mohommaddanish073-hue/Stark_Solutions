from django.conf import settings

from briefs.services import demo


def app_context(request):
    ui_theme = request.session.get("briefready_ui", "editorial")
    if ui_theme not in ("classic", "editorial"):
        ui_theme = "editorial"
    return {
        "demo_mode": settings.BRIEFREADY_DEMO_MODE,
        "demo_sample": demo.DEMO_SAMPLE,
        "app_name": "BriefReady",
        "ui_theme": ui_theme,
    }
