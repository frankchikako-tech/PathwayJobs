import re

from django.conf import settings
from django.contrib import admin
from django.contrib.auth import views as auth_views
from django.urls import include, path, re_path
from django.views.static import serve as serve_static

from accounts.forms import EmailVerifiedAuthenticationForm
from accounts.views import (
    PasswordResetConfirmView,
    PasswordResetRequestView,
    RateLimitedLoginView,
    RegisterPageView,
    ResendVerificationView,
    VerifyEmailView,
)
from core.views import health_live, health_ready, home
from employers.web_views import CompanyProfileEditView, DashboardView

urlpatterns = [
    path("django-admin/", admin.site.urls),
    # Deployment health checks — unauthenticated, on purpose (a load
    # balancer/orchestrator has no PathwayJobs credentials); see
    # core/views.py for why each is deliberately minimal.
    path("health/", health_live, name="health-live"),
    path("health/ready/", health_ready, name="health-ready"),
    path("api/auth/", include("accounts.urls")),
    path("api/", include("employers.urls")),
    path("api/", include("opportunities.api_urls")),
    path("api/", include("applications.api_urls")),
    path("api/", include("students.api_urls")),
    path("api/", include("assessments.api_urls")),
    path("api/", include("experiences.api_urls")),
    path("api/", include("verification.urls")),
    path("api/", include("notifications.api_urls")),
    path("api/", include("operations.api_urls")),
    path("api/", include("engagement.api_urls")),
    path("api/", include("saved_searches.api_urls")),
    path("api/", include("messaging.api_urls")),
    path("api/", include("moderation.api_urls")),
    # Server-rendered web UI (session auth) — separate from the token-
    # authenticated JSON API above, same User/Employer models underneath.
    path("", home, name="home"),
    path(
        "login/",
        RateLimitedLoginView.as_view(
            template_name="registration/login.html",
            authentication_form=EmailVerifiedAuthenticationForm,
        ),
        name="login",
    ),
    path("logout/", auth_views.LogoutView.as_view(), name="logout"),
    path("register/", RegisterPageView.as_view(), name="register-page"),
    path(
        "verify-email/<uidb64>/<token>/",
        VerifyEmailView.as_view(),
        name="verify-email",
    ),
    path(
        "verify-email/resend/",
        ResendVerificationView.as_view(),
        name="resend-verification",
    ),
    path(
        "password-reset/",
        PasswordResetRequestView.as_view(),
        name="password-reset-request",
    ),
    path(
        "password-reset/<uidb64>/<token>/",
        PasswordResetConfirmView.as_view(),
        name="password-reset-confirm",
    ),
    path("dashboard/", DashboardView.as_view(), name="dashboard"),
    path("company/edit/", CompanyProfileEditView.as_view(), name="company-profile-edit"),
    path("", include("opportunities.urls")),
    path("", include("applications.urls")),
    path("", include("students.urls")),
    path("", include("assessments.urls")),
    path("", include("experiences.urls")),
    path("", include("notifications.urls")),
    path("staff/", include("operations.urls")),
    path("", include("engagement.urls")),
    path("", include("saved_searches.urls")),
    path("", include("messaging.urls")),
    path("", include("moderation.urls")),
]

# Deliberately NOT the `django.conf.urls.static.static()` helper, and
# deliberately NOT gated on `DEBUG` — see settings.py's own comment on
# MEDIA_ROOT: it is intentionally the *public*, unprotected media area
# (student avatars today; resumes and anything else access-controlled
# live under PROTECTED_MEDIA_ROOT instead, served only through their own
# authorization-checked views — see applications/web_views.py).
#
# `static()` looks like the obvious tool here, but its own source has a
# hard-coded `if not settings.DEBUG: return []` — it silently produces
# *zero* URL patterns outside DEBUG, no matter how it's called, which
# was the actual, previously-invisible production bug: a student's
# uploaded avatar saved successfully but 404'd on every attempt to
# display it, because nothing served MEDIA_URL at all once DEBUG=False.
# Wiring `django.views.static.serve` directly (what `static()` itself
# wraps, once its DEBUG guard is out of the way) is the fix. Django's
# own docs note this view is not optimized for high-traffic production
# serving compared to a real web server/CDN/object-storage service —
# true, and worth revisiting if this app outgrows it — but it is not a
# security regression for this specific, narrow use: MEDIA_ROOT only
# ever contains files that were already validated on upload
# (ImageField/FileField) and were always intended to be public.
urlpatterns += [
    re_path(
        r"^%s(?P<path>.*)$" % re.escape(settings.MEDIA_URL.lstrip("/")),
        serve_static,
        {"document_root": settings.MEDIA_ROOT},
    ),
]
