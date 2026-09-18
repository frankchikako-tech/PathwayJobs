from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.contrib.auth import views as auth_views
from django.urls import include, path

from accounts.forms import EmailVerifiedAuthenticationForm
from accounts.views import (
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

if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
