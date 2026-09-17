import pytest
from django.contrib.staticfiles.storage import staticfiles_storage
from django.template.loader import render_to_string
from django.test import override_settings
from django.urls import reverse

from core.factories import StudentFactory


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
