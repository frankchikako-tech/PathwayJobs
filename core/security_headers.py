"""A small, hand-rolled Content-Security-Policy middleware — Django has
no built-in CSP support, and this project deliberately avoids adding a
new dependency (e.g. django-csp) for a single response header this
short.

The policy is NOT maximally strict, and that is a deliberate, documented
trade-off, not an oversight: this app has two real, load-bearing inline
`<script>` blocks in templates/base.html (the anti-flash-of-wrong-theme
script, which *must* run before first paint, and the Tawk.to chat widget
loader) and inline `<style>` blocks in templates/home.html and
templates/500.html. Rewriting all of that to a nonce-based CSP was
judged higher-risk than the marginal hardening it buys here — 500.html
in particular is deliberately self-contained with no template
inheritance (see its own docstring) specifically so it still renders if
something else is broken, and threading a per-request nonce through it
would undo that independence. `'unsafe-inline'` for script-src/style-src
is the resulting, explicit limitation — see the security report for
what this does and does not protect against.

Third-party allowances exist for exactly two vendors this app actually
loads: Google Fonts (Inter, imported in static/css/main.css and again in
home.html's own inline styles) and Tawk.to (the live-chat widget in
base.html).

The Tawk.to allowance was originally just `*.tawk.to`, guessed without
being able to browser-test it (no headless browser in this
environment) — and it turned out to be wrong: the widget visibly failed
to display. Root cause, found by actually downloading and reading
Tawk.to's own served JS (`embed.tawk.to/.../twk-main.js`, ~324KB,
fetched directly via curl rather than guessed at) rather than guessing
again: it loads resources from several origins a `*.tawk.to` wildcard
does not cover, because a CSP wildcard matches subdomains only, never
the bare parent domain —
  - `https://tawk.to` itself (bare, not a subdomain — `*.tawk.to`
    never matches this)
  - `https://tawk.link` (a *different* domain entirely, used for
    shortened chat/profile-image links)
  - `https://s3.amazonaws.com` (agent profile-image uploads, under a
    `tawk-to-pi/` prefix)
  - `wss://<dynamic>.tawk.to` (the realtime socket server, still a
    `*.tawk.to` subdomain, just chosen at runtime — already covered)
This is what "browser-verified" actually means when there's no browser
available: reading the vendor's real, current script instead of
guessing its infrastructure from the vendor name alone.

A second round of the same lesson: the widget still rendered with
"broken/missing pieces" after the fix above, because the bundle also
dynamically injects its own `<link rel="stylesheet">` tags
(`createElement("link")`, checked against a `.css` suffix, confirmed by
reading the same bundle again) — governed by `style-src`, which had
never been given any Tawk.to origin at all, only Google Fonts. Without
its own stylesheet, the widget's DOM still renders, just completely
unstyled: no icons, no layout, no positioning — which is exactly what
"pieces are broken/missing" looks like from the outside.
"""

CSP_DIRECTIVES = {
    "default-src": ["'self'"],
    "script-src": [
        "'self'", "'unsafe-inline'",
        "https://embed.tawk.to", "https://*.tawk.to", "https://tawk.to",
    ],
    "style-src": [
        "'self'", "'unsafe-inline'", "https://fonts.googleapis.com",
        "https://embed.tawk.to", "https://*.tawk.to", "https://tawk.to",
    ],
    "font-src": [
        "'self'", "https://fonts.gstatic.com", "data:",
        "https://embed.tawk.to", "https://*.tawk.to", "https://tawk.to",
    ],
    "img-src": [
        "'self'", "data:",
        "https://*.tawk.to", "https://tawk.to", "https://tawk.link", "https://s3.amazonaws.com",
    ],
    # Notification-sound files (.mp3/.wav/.ogg), confirmed present in the
    # widget's own bundle — with no media-src set, these fall back to
    # default-src 'self' and would be silently blocked.
    "media-src": ["'self'", "https://*.tawk.to", "https://tawk.to"],
    "connect-src": [
        "'self'",
        "https://*.tawk.to", "https://tawk.to", "wss://*.tawk.to", "https://s3.amazonaws.com",
    ],
    "frame-src": ["https://*.tawk.to", "https://tawk.to"],
    "object-src": ["'none'"],
    "base-uri": ["'self'"],
    # Belt-and-suspenders with X_FRAME_OPTIONS = "DENY" (settings.py) —
    # CSP's own clickjacking control, respected by browsers that ignore
    # X-Frame-Options in some contexts (e.g. some modern browsers only
    # honor frame-ancestors for certain navigation types).
    "frame-ancestors": ["'none'"],
    # No form on this site should ever submit to a third-party origin.
    "form-action": ["'self'"],
}


def _build_header_value():
    return "; ".join(
        f"{directive} {' '.join(sources)}" for directive, sources in CSP_DIRECTIVES.items()
    )


_CSP_HEADER_VALUE = _build_header_value()


class ContentSecurityPolicyMiddleware:
    """Sets Content-Security-Policy on every response. Placed after
    WhiteNoise in MIDDLEWARE so it still applies to WhiteNoise-served
    static files (a stray inline-script CSP violation report from a
    cached static HTML file would be confusing) — see settings.py."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        response.headers.setdefault("Content-Security-Policy", _CSP_HEADER_VALUE)
        return response
