from django.conf import settings
from django.conf.urls.static import static
from django.urls import include, path
from django.views.generic import RedirectView

urlpatterns = [
    path("favicon.ico", RedirectView.as_view(url="/static/images/favicon.png", permanent=True)),
    path("", include("briefs.urls")),
]

handler404 = "briefs.views.custom_404"
handler500 = "briefs.views.custom_500"

if settings.DEBUG:
    urlpatterns += static(settings.STATIC_URL, document_root=settings.BASE_DIR / "static")
