import pytest
from django.contrib.staticfiles.storage import staticfiles_storage
from django.template.loader import render_to_string
from django.test import RequestFactory, override_settings
from django.urls import reverse

from core.factories import AdminFactory, EmployerFactory, StudentFactory
from core.utils import safe_next_url


class TestSafeNextUrl:
    """core.utils.safe_next_url — the guard every `redirect(request.POST.
    get("next") or ...)` call site in this codebase goes through, since
    an unvalidated `next` is a known Django open-redirect vector (a
    request path starting with `//` is browser-interpreted as
    protocol-relative to a *different host*)."""

    factory = RequestFactory()

    def _request(self, next_value, method="post"):
        data = {"next": next_value} if next_value is not None else {}
        request = getattr(self.factory, method)("/some/path/", data)
        return request

    def test_missing_next_uses_fallback(self):
        request = self._request(None)
        assert safe_next_url(request, "home") == reverse("home")

    def test_same_origin_relative_path_is_allowed(self):
        request = self._request("/find-opportunities/?type=job")
        assert safe_next_url(request, "home") == "/find-opportunities/?type=job"

    @pytest.mark.parametrize(
        "malicious",
        [
            "https://evil.example.com/phish",
            "//evil.example.com/phish",
            "http://evil.example.com",
            "javascript:alert(1)",
            "\t//evil.example.com",
        ],
    )
    def test_off_site_or_dangerous_scheme_falls_back(self, malicious):
        request = self._request(malicious)
        assert safe_next_url(request, "home") == reverse("home")


@pytest.mark.django_db
class TestErrorPages:
    """Phase 4.1 — custom error templates. DEBUG must be False for Django
    to use these instead of its own debug traceback page; `Http404` is
    raised constantly throughout this codebase on purpose (the "404, not
    403, never confirm existence" privacy convention), so a polished 404
    page is a real, frequently-hit surface, not an edge case."""

    @override_settings(DEBUG=False, ALLOWED_HOSTS=["testserver"])
    def test_404_uses_custom_template(self, client):
        response = client.get("/this-page-does-not-exist/")
        assert response.status_code == 404
        assert b"We can't find that page" in response.content
        assert b"Traceback" not in response.content

    @override_settings(DEBUG=False, ALLOWED_HOSTS=["testserver"])
    def test_403_uses_custom_template_for_wrong_role(self, client):
        student = StudentFactory()
        client.force_login(student)
        response = client.get(reverse("staff-dashboard"))
        assert response.status_code == 403
        assert b"You don't have access to this page" in response.content

    def test_500_template_renders_standalone_without_context(self):
        """500.html deliberately does not extend base.html or rely on
        context processors (Django's own documented guidance — a real
        500 might mean the database or a context processor itself is
        broken, and a page that depends on either to render risks
        failing a second time). Rendered with an empty context here to
        prove that independence holds."""
        html = render_to_string("500.html", {})
        assert "Something went wrong" in html
        assert "<html" in html


@pytest.mark.django_db
class TestHomepageContent:
    """Phase 4.3 — the homepage tells the actual product story (problem,
    what the platform does, student/employer sections, evidence,
    how-it-works, differentiation, trust, mission/vision) rather than a
    minimal hero+three-cards page, and adapts its call-to-action by who's
    looking at it instead of showing "Register" to someone already
    signed in."""

    def test_anonymous_sees_full_story_and_register_ctas(self, client):
        response = client.get(reverse("home"))
        content = response.content.decode()
        assert response.status_code == 200
        # The core message and every required story beat.
        assert "Build experience. Show what you can do. Get hired." in content
        assert "Getting started can be the hardest part" in content
        assert "just say you can do it. Show it." in content
        assert "Why PathwayJobs is different" in content
        assert "What you can count on" in content
        assert "Mission" in content
        assert "Vision" in content
        # Adaptive CTA: anonymous visitor gets a way to find opportunities
        # and a way into employer registration, never a bare dashboard link.
        assert reverse("opportunity-browse") in content
        assert "Find Opportunities" in content
        assert "I&#x27;m an Employer" in content or "I'm an Employer" in content

    def test_no_fake_statistics_or_ai_marketing_language(self, client):
        response = client.get(reverse("home"))
        content = response.content.decode().lower()
        for banned in [
            "unlock your potential",
            "transform your career",
            "revolutionize",
            "next-generation talent",
            "seamless experience",
            "empower your future",
            "supercharge",
            "ai-powered",
            "10,000+",
            "5,000 employers",
            "98%",
        ]:
            assert banned not in content

    def test_no_talent_score_or_hireability_score_claimed(self, client):
        """The homepage explicitly disclaims a talent/hireability score
        as a real feature ("PathwayJobs doesn't calculate a 'talent
        score'") — a deliberate, honest negation, not the phrase being
        absent altogether. What must never appear is the phrase used to
        *offer* one, e.g. "your talent score" or "calculate your
        hireability score:"."""
        response = client.get(reverse("home"))
        content = response.content.decode().lower()
        assert "your talent score" not in content
        assert "hireability score" not in content
        assert "calculate a" in content and "talent score" in content

    def test_student_sees_explore_opportunities_not_register(self, client):
        student = StudentFactory()
        client.force_login(student)
        response = client.get(reverse("home"))
        content = response.content.decode()
        assert "Explore Opportunities" in content
        assert "Go to My Dashboard" in content
        assert reverse("student-dashboard") in content

    def test_employer_sees_find_talent_not_register(self, client):
        employer = EmployerFactory()
        client.force_login(employer.owner)
        response = client.get(reverse("home"))
        content = response.content.decode()
        assert "Find Talent" in content
        assert "Go to My Dashboard" in content
        assert reverse("dashboard") in content

    def test_admin_sees_operations_cta(self, client):
        admin = AdminFactory()
        client.force_login(admin)
        response = client.get(reverse("home"))
        content = response.content.decode()
        assert "Go to Operations" in content
        assert reverse("staff-dashboard") in content

    def test_homepage_title_identifies_pathwayjobs(self, client):
        response = client.get(reverse("home"))
        content = response.content.decode()
        assert "<title>PathwayJobs" in content


@pytest.mark.django_db
class TestFooter:
    """Phase 4.2 — a reusable global footer in base.html, so it appears
    on every page. Only links to real, already-existing pages."""

    def test_footer_renders_on_home_page(self, client):
        response = client.get(reverse("home"))
        content = response.content.decode()
        assert "site-footer" in content
        assert "PathwayJobs" in content

    def test_footer_links_resolve_to_real_pages(self, client):
        response = client.get(reverse("home"))
        content = response.content.decode()
        assert reverse("opportunity-browse") in content
        assert reverse("login") in content
        assert reverse("register-page") in content

    def test_footer_renders_for_authenticated_user(self, client):
        student = StudentFactory()
        client.force_login(student)
        response = client.get(reverse("student-dashboard"))
        assert response.status_code == 200
        assert "site-footer" in response.content.decode()

    def test_footer_shows_mission_and_vision(self, client):
        response = client.get(reverse("home"))
        content = response.content.decode()
        assert "Mission" in content
        assert "Vision" in content
        assert "help students turn education and skills into real opportunities" in content.lower()

    def test_footer_shows_real_account_links_for_authenticated_student(self, client):
        student = StudentFactory()
        client.force_login(student)
        response = client.get(reverse("home"))
        content = response.content.decode()
        assert reverse("my-applications") in content
        assert reverse("my-evidence-profile") in content
        # No dead-end "Register as a Student" link shown to someone who
        # already has a student account.
        assert "Register as a Student" not in content

    def test_footer_shows_real_account_links_for_authenticated_employer(self, client):
        employer = EmployerFactory()
        client.force_login(employer.owner)
        response = client.get(reverse("home"))
        content = response.content.decode()
        assert reverse("talent-discover") in content
        assert reverse("opportunity-create") in content
        assert "Register as an Employer" not in content

    def test_footer_never_shows_employer_only_links_to_a_student(self, client):
        """Section 17's "do not expose links that require permissions
        without handling authentication correctly" — a student should
        never be shown the employer-only Post-an-Opportunity link."""
        student = StudentFactory()
        client.force_login(student)
        response = client.get(reverse("home"))
        content = response.content.decode()
        assert reverse("opportunity-create") not in content


@pytest.mark.django_db
class TestThemeToggle:
    """Phase 4.2 — dark mode. The toggle itself is a plain server-
    rendered button (no theme decided server-side — persistence is
    client-only, via theme.js/localStorage), so what's actually testable
    through Django is: the button and its accessible label render, the
    anti-flash inline script and theme.js are both present, and the CSS
    file itself defines the dark-theme token overrides."""

    def test_theme_toggle_renders_with_accessible_label(self, client):
        response = client.get(reverse("home"))
        content = response.content.decode()
        assert 'id="theme-toggle"' in content
        assert "Change color theme" in content

    def test_theme_script_referenced(self, client):
        response = client.get(reverse("home"))
        content = response.content.decode()
        # WhiteNoise's manifest storage serves a content-hashed filename
        # (theme.<hash>.js), never the literal "theme.js" — check for the
        # resolved URL the {% static %} tag actually produced.
        assert staticfiles_storage.url("js/theme.js") in content

    def test_anti_flash_inline_script_present(self, client):
        response = client.get(reverse("home"))
        content = response.content.decode()
        assert "pathwayjobs-theme" in content
        assert "<script>" in content

    def test_theme_js_static_file_serves(self, client):
        # WhiteNoise serves static files as a streaming response (no
        # plain `.content`), collected here the same way.
        response = client.get(staticfiles_storage.url("js/theme.js"))
        assert response.status_code == 200
        body = b"".join(response.streaming_content)
        assert b"pathwayjobs-theme" in body

    def test_css_defines_dark_theme_tokens(self, client):
        response = client.get(staticfiles_storage.url("css/main.css"))
        body = b"".join(response.streaming_content).decode()
        assert '[data-theme="dark"]' in body
        assert "prefers-color-scheme: dark" in body


@pytest.mark.django_db
class TestSecurityHeaders:
    """Security-hardening pass — see core/security_headers.py and
    pathwayjobs/settings.py's SECURE_* block."""

    def test_content_security_policy_present_on_every_page(self, client):
        response = client.get(reverse("home"))
        assert "Content-Security-Policy" in response
        csp = response["Content-Security-Policy"]
        assert "default-src 'self'" in csp
        assert "object-src 'none'" in csp
        assert "frame-ancestors 'none'" in csp

    def test_content_security_policy_present_on_404(self, client):
        """Headers must not depend on the view actually rendering
        content — a 404 (or any error page) still needs the same
        protections."""
        response = client.get("/this-page-does-not-exist/")
        assert response.status_code == 404
        assert "Content-Security-Policy" in response

    def test_x_frame_options_and_nosniff_present(self, client):
        response = client.get(reverse("home"))
        assert response["X-Frame-Options"] == "DENY"
        assert response["X-Content-Type-Options"] == "nosniff"

    def test_csp_allows_every_origin_the_tawk_to_widget_actually_uses(self, client):
        """A regression test for two real, successive incidents, each
        found by actually reading Tawk.to's served JS bundle rather than
        guessing at its infrastructure: (1) the original CSP only
        allowed `*.tawk.to`, a subdomain wildcard that misses the bare
        `tawk.to` domain, `tawk.link` (a different domain entirely), and
        `s3.amazonaws.com` (profile-image uploads) — the widget failed
        to display at all; (2) after fixing that, the widget still
        rendered with broken/missing pieces, because `style-src` and
        `font-src` had never been given any Tawk.to origin — the bundle
        dynamically injects its own `<link rel="stylesheet">`, so
        without it the widget's DOM renders completely unstyled. Checks
        each origin against the *specific* directive that needs it, not
        just "appears somewhere in the header," so a future edit that
        drops one directive's entry can't hide behind another
        directive's mention of the same string."""
        response = client.get(reverse("home"))
        csp = response["Content-Security-Policy"]
        directives = dict(part.strip().split(" ", 1) for part in csp.split(";") if part.strip())

        tawk_origins = ["https://embed.tawk.to", "https://*.tawk.to", "https://tawk.to"]
        for directive in ["script-src", "style-src", "font-src"]:
            for origin in tawk_origins:
                assert origin in directives[directive], f"{origin} missing from {directive}"

        assert "https://tawk.link" in directives["img-src"]
        assert "https://s3.amazonaws.com" in directives["img-src"]
        assert "wss://*.tawk.to" in directives["connect-src"]
        # media-src doesn't list embed.tawk.to explicitly -- https://*.tawk.to
        # already covers it as a subdomain wildcard.
        assert "https://*.tawk.to" in directives["media-src"]
        assert "https://tawk.to" in directives["media-src"]

    def test_debug_is_false_style_error_pages_do_not_leak_internals(self, settings, client):
        """DEBUG=True locally is expected — but the custom error
        templates themselves (used whenever DEBUG=False) must never
        reference anything that would leak internals regardless."""
        settings.DEBUG = False
        settings.ALLOWED_HOSTS = ["testserver"]
        response = client.get("/this-page-does-not-exist/")
        assert response.status_code == 404
        content = response.content.decode()
        assert "Traceback" not in content
        assert "SECRET_KEY" not in content
        assert str(settings.BASE_DIR) not in content


@pytest.mark.django_db
class TestMediaServingInProduction:
    """A real incident: a student's uploaded avatar saved successfully
    but always 404'd when displayed, because pathwayjobs/urls.py used
    `django.conf.urls.static.static()`, which has its own hard-coded
    `if not settings.DEBUG: return []` — it produces *zero* URL patterns
    outside DEBUG mode no matter how it's called (confirmed by reading
    Django's own source, not assumed). The fix wires
    `django.views.static.serve` directly via `re_path`, bypassing that
    guard — safe specifically because MEDIA_ROOT only ever holds files
    already validated on upload and always intended to be public (see
    settings.py's own comment distinguishing it from
    PROTECTED_MEDIA_ROOT)."""

    ONE_PIXEL_GIF = (
        b"GIF87a\x01\x00\x01\x00\x80\x00\x00\xff\xff\xff\x00\x00\x00,"
        b"\x00\x00\x00\x00\x01\x00\x01\x00\x00\x02\x02D\x01\x00;"
    )

    def _profile_with_avatar(self):
        from django.core.files.uploadedfile import SimpleUploadedFile

        from students.models import StudentProfile

        student = StudentFactory()
        profile = StudentProfile.objects.create(user=student)
        profile.avatar.save(
            "test.gif",
            SimpleUploadedFile("test.gif", self.ONE_PIXEL_GIF, content_type="image/gif"),
        )
        profile.save()
        return profile

    def test_uploaded_avatar_serves_in_debug_mode(self, client):
        profile = self._profile_with_avatar()
        response = client.get(profile.avatar.url)
        assert response.status_code == 200

    def test_uploaded_avatar_serves_with_debug_false(self, client, settings):
        """The actual regression: this must not 404 once DEBUG=False,
        which is the real production configuration."""
        profile = self._profile_with_avatar()
        settings.DEBUG = False
        settings.ALLOWED_HOSTS = ["testserver"]

        response = client.get(profile.avatar.url)

        assert response.status_code == 200
        content = (
            b"".join(response.streaming_content)
            if hasattr(response, "streaming_content")
            else response.content
        )
        assert content == self.ONE_PIXEL_GIF

    def test_unknown_media_path_is_a_clean_404_not_debug_false(self, client, settings):
        settings.DEBUG = False
        settings.ALLOWED_HOSTS = ["testserver"]
        response = client.get("/media/student_avatars/does-not-exist.gif")
        assert response.status_code == 404
