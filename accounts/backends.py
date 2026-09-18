from django.contrib.auth import get_user_model
from django.contrib.auth.backends import ModelBackend


class EmailAuthBackend(ModelBackend):
    """Authenticates by email + password instead of username + password.

    `User.USERNAME_FIELD` is deliberately left as `"username"` (not
    changed to `"email"`) — `username` still exists and matters
    elsewhere in this app (student public-profile URLs are keyed on it,
    e.g. `/students/<username>/`, and it's still shown as the account's
    identity in the nav/admin). This backend only changes what *logging
    in* looks up by; nothing about the user model itself changes.

    The `username` keyword argument here is Django's generic
    `authenticate(request, username=..., password=...)` convention, not
    a reference to the model field of the same name — both the web login
    form and the API login serializer deliberately pass the submitted
    *email address* through under that same keyword (see
    accounts/forms.py::EmailVerifiedAuthenticationForm and
    accounts/serializers.py::EmailVerifiedAuthTokenSerializer), which is
    what this backend actually looks up.

    `email__iexact` matches how `django.core.validators.EmailValidator`
    and most real mail systems treat the domain part case-insensitively
    (and, pragmatically, most users don't remember or care about the
    exact case they registered with) — case sensitivity here would be a
    usability trap, not a security property worth keeping."""

    def authenticate(self, request, username=None, password=None, **kwargs):
        if username is None or password is None:
            return None
        UserModel = get_user_model()
        try:
            user = UserModel.objects.get(email__iexact=username)
        except UserModel.DoesNotExist:
            # Still runs the password hasher even when no user matches —
            # the same timing-attack mitigation ModelBackend.authenticate
            # itself uses (see its own `run the default password hasher
            # once to reduce the timing difference` comment), so a
            # nonexistent email can't be distinguished from a wrong
            # password by response time.
            UserModel().set_password(password)
            return None
        if user.check_password(password) and self.user_can_authenticate(user):
            return user
        return None
