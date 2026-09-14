from django.contrib.auth.mixins import LoginRequiredMixin, UserPassesTestMixin
from django.shortcuts import render


class RoleRequiredMixin(LoginRequiredMixin, UserPassesTestMixin):
    """Unauthenticated -> redirect to login (LoginRequiredMixin's default).
    Authenticated but wrong role -> 403 page, not a login redirect, since
    redirecting an already-authenticated user to log in again is the wrong
    UX for a permission failure. Subclasses set `required_role` to one of
    accounts.models.User.Role's values."""

    login_url = "login"
    required_role = None

    def test_func(self):
        return self.request.user.role == self.required_role

    def handle_no_permission(self):
        if not self.request.user.is_authenticated:
            return super().handle_no_permission()
        return render(self.request, "errors/403.html", status=403)
