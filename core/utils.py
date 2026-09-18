from django.urls import reverse
from django.utils.http import url_has_allowed_host_and_scheme


def safe_next_url(request, fallback):
    """Validate a POSTed `next` redirect target the same way Django's own
    `LoginView` validates its `next` GET parameter — via
    `url_has_allowed_host_and_scheme`, which checks both the host (never
    redirect off-site) and the scheme (never `javascript:`, `data:`,
    etc.). `fallback` is a URL name to `reverse()` when `next` is
    missing or unsafe.

    Every `redirect(request.POST.get("next") or ...)` call in this
    codebase goes through this instead of trusting `next` directly. That
    pattern is a known Django open-redirect footgun even though `next`
    here is only ever populated from this app's own
    `request.get_full_path()` (never a truly external value): a request
    path starting with `//` is treated by browsers as protocol-relative
    to a *different host*, so a crafted link to this app's own domain
    can still smuggle an off-site redirect target through `next` once
    it's echoed back unvalidated."""
    next_url = request.POST.get("next") or request.GET.get("next")
    if next_url and url_has_allowed_host_and_scheme(
        url=next_url,
        allowed_hosts={request.get_host()},
        require_https=request.is_secure(),
    ):
        return next_url
    return reverse(fallback)
