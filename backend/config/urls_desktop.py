"""Desktop URLconf: the learner-facing server routes, /api/desktop/, and the bundled web app."""
from django.urls import include, path, re_path

from apps.billing.views import UserTechSubscriptionsView
from config.urls import *  # noqa: F401,F403
from config.urls import urlpatterns as _server_urlpatterns
from desktop import spa

# Hosted-product routes with no screen in the desktop app (admin site and panel,
# payments, teams, forum, sign-up/sign-in/password reset, sales, API docs). Code
# that is not routed cannot be attacked, so they are not served locally.
_SERVER_ONLY = (
    "django-admin/", "api/admin/", "api/billing/", "api/org/", "api/community/",
    "api/sales/", "api/contact/", "api/schema/", "api/docs/", "sitemap",
    "api/auth/register/", "api/auth/login/", "api/auth/send-otp/", "api/auth/verify-otp/",
    "api/auth/forgot-password/", "api/auth/reset-password/", "api/auth/change-password/",
    "api/auth/social/", "api/auth/mfa/", "api/auth/account/",
)

urlpatterns = (
    [
        path("api/desktop/", include("desktop.urls")),
        # The one billing read the lab screen makes.
        path("api/billing/subscriptions/", UserTechSubscriptionsView.as_view()),
    ]
    + [p for p in _server_urlpatterns if not str(p.pattern).startswith(_SERVER_ONLY)]
    # Last: everything that is not an API/media/admin route is the single-page app.
    + [re_path(r"^(?!api/|ws/|media/|django-admin/|static/)(?P<path>.*)$", spa.serve_spa)]
)
