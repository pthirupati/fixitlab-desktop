"""Desktop URLconf: the full server routes, /api/desktop/, and the bundled web app."""
from django.urls import include, path, re_path

from config.urls import *  # noqa: F401,F403
from config.urls import urlpatterns as _server_urlpatterns
from desktop import spa

urlpatterns = (
    [path("api/desktop/", include("desktop.urls"))]
    + list(_server_urlpatterns)
    # Last: everything that is not an API/media/admin route is the single-page app.
    + [re_path(r"^(?!api/|ws/|media/|django-admin/|static/)(?P<path>.*)$", spa.serve_spa)]
)
