import pytest
from django.contrib.staticfiles.storage import staticfiles_storage
from django.template.loader import render_to_string
from django.test import override_settings
from django.urls import reverse

from core.factories import AdminFactory, EmployerFactory, StudentFactory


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
