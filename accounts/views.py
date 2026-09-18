from django.contrib import messages
from django.contrib.auth import login
from django.contrib.auth import views as auth_views
from django.contrib.auth.forms import SetPasswordForm
from django.contrib.auth.tokens import default_token_generator
from django.shortcuts import redirect, render
from django.urls import reverse_lazy
from django.utils.encoding import force_str
from django.utils.http import urlsafe_base64_decode
from django.views import View
from rest_framework import generics, permissions, status
from rest_framework.authtoken.views import ObtainAuthToken
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from core.ratelimit import RateLimitExceeded, check_and_record

from .emails import send_password_reset_email, send_verification_email, send_welcome_email
from .forms import EmployerRegistrationForm, PasswordResetRequestForm, StudentRegistrationForm
from .models import User
from .serializers import (
    EmailVerifiedAuthTokenSerializer,
    EmployerRegisterSerializer,
    StudentRegisterSerializer,
    UserSerializer,
)
from .tokens import email_verification_token

# Rate limits shared by the web and API views below — see
# core/ratelimit.py for the mechanism (per-IP, DB-backed via AuditLog).
# Deliberately per-IP, not per-account: locking out an *account* after N
# failed attempts lets an attacker who doesn't even have the password
# deny a real user access just by failing it on purpose (a well-known
# footgun with naive login-lockout implementations).
_LOGIN_RATE_LIMIT = {"limit": 10, "window_seconds": 300}
_REGISTRATION_RATE_LIMIT = {"limit": 5, "window_seconds": 600}
_RESEND_VERIFICATION_RATE_LIMIT = {"limit": 5, "window_seconds": 600}
_PASSWORD_RESET_RATE_LIMIT = {"limit": 5, "window_seconds": 600}


class RateLimitedLoginView(auth_views.LoginView):
    """The web login route (see pathwayjobs/urls.py) — identical to
    Django's own `LoginView` except for the rate-limit check before any
    credential is even looked at."""

    def post(self, request, *args, **kwargs):
        try:
            check_and_record(
                request, "login.attempt", identifier=request.POST.get("username", ""),
                **_LOGIN_RATE_LIMIT,
            )
        except RateLimitExceeded:
            form = self.get_form()
            form.add_error(
                None, "Too many login attempts. Please wait a few minutes and try again."
            )
            return self.render_to_response(self.get_context_data(form=form))
        return super().post(request, *args, **kwargs)


class EmailVerifiedObtainAuthToken(ObtainAuthToken):
    """See EmailVerifiedAuthTokenSerializer — identical to DRF's own
    `obtain_auth_token` view otherwise, plus the same rate limit as the
    web login route above."""

    serializer_class = EmailVerifiedAuthTokenSerializer

    def post(self, request, *args, **kwargs):
        try:
            check_and_record(
                request, "login.attempt", identifier=request.data.get("email", ""),
                **_LOGIN_RATE_LIMIT,
            )
        except RateLimitExceeded:
            return Response(
                {"detail": "Too many login attempts. Please wait a few minutes and try again."},
                status=status.HTTP_429_TOO_MANY_REQUESTS,
            )
        return super().post(request, *args, **kwargs)


_ROLE_SERIALIZERS = {
    User.Role.STUDENT: StudentRegisterSerializer,
    User.Role.EMPLOYER: EmployerRegisterSerializer,
}


class RegisterView(generics.CreateAPIView):
    """Public registration. Restricted to student/employer roles — admin
    accounts are never self-service, keeping the highest-privilege role
    off the public API surface entirely. `role` picks which serializer
    handles the request — student registration never has a `username`
    field to spoof at all (see StudentRegisterSerializer); employer
    registration is unchanged by Phase 4.2.

    Deliberately does not return an auth token: the account this creates
    cannot log in yet (see accounts/forms.py::EmailVerifiedAuthenticationForm
    and its API equivalent in accounts/serializers.py) until the address
    is verified via the link `serializer.save()` (through
    send_verification_email) just sent."""

    queryset = User.objects.all()
    permission_classes = [permissions.AllowAny]

    def get_serializer_class(self):
        serializer_class = _ROLE_SERIALIZERS.get(self.request.data.get("role"))
        if serializer_class is None:
            raise ValidationError({"role": ["Must be 'student' or 'employer'."]})
        return serializer_class

    def create(self, request, *args, **kwargs):
        try:
            check_and_record(
                request,
                "registration.attempt",
                identifier=request.data.get("email", ""),
                **_REGISTRATION_RATE_LIMIT,
            )
        except RateLimitExceeded:
            return Response(
                {"detail": "Too many registration attempts. Please try again later."},
                status=status.HTTP_429_TOO_MANY_REQUESTS,
            )
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user = serializer.save()
        return Response(
            {
                "user": UserSerializer(user).data,
                "detail": "Registration successful. Check your email to verify your "
                "account before logging in.",
            },
            status=status.HTTP_201_CREATED,
        )


_ROLE_FORMS = {
    User.Role.STUDENT: StudentRegistrationForm,
    User.Role.EMPLOYER: EmployerRegistrationForm,
}


class RegisterPageView(View):
    """Browser registration. Two genuinely different forms behind one
    URL/view (`register-page`, unchanged, so every existing link to it
    keeps working) — a student registers with a name (username generated
    server-side, see accounts/services.py), an employer still registers
    with a username, exactly as before this phase. `role` (from the query
    string on GET, from POST data on submit) selects which; with no valid
    role selected at all, this renders a plain "which are you"
    role-picker instead of a form — never a generic form accepting an
    arbitrary `role` value, which is also what keeps `role=admin` (or
    any other junk) from doing anything but re-showing that picker.

    Deliberately does not log the new account in: it cannot log in yet
    (see EmailVerifiedAuthenticationForm) until its email is verified via
    the link `form.save()` (through send_verification_email) just sent."""

    template_name = "registration/register.html"

    def get(self, request):
        role = request.GET.get("role")
        form_class = _ROLE_FORMS.get(role)
        if form_class is None:
            return render(request, self.template_name, {"role": None})
        return render(request, self.template_name, {"role": role, "form": form_class()})

    def post(self, request):
        role = request.POST.get("role")
        form_class = _ROLE_FORMS.get(role)
        if form_class is None:
            return render(request, self.template_name, {"role": None})

        try:
            check_and_record(
                request,
                "registration.attempt",
                identifier=request.POST.get("email", ""),
                **_REGISTRATION_RATE_LIMIT,
            )
        except RateLimitExceeded:
            messages.error(request, "Too many registration attempts. Please try again later.")
            return render(request, self.template_name, {"role": role, "form": form_class()})

        form = form_class(request.POST)
        if not form.is_valid():
            return render(request, self.template_name, {"role": role, "form": form})

        form.save()
        messages.success(
            request,
            "Registration successful! Check your email for a link to verify your "
            "account before logging in.",
        )
        return redirect(reverse_lazy("login"))


class VerifyEmailView(View):
    """The link sent by send_verification_email. `uidb64`/`token` mirror
    Django's own password-reset URL shape exactly (same base64-encoded pk,
    same kind of signed token — see accounts/tokens.py) — a well-trodden,
    already-audited pattern rather than a new one invented for this.

    An already-verified account decoding successfully but re-using a
    since-invalidated token (its own first use flips `email_verified`,
    which changes what the token was signed against — see
    EmailVerificationTokenGenerator's docstring) is treated as a friendly
    no-op, not an error: there is nothing left to do but point them at
    login."""

    invalid_template_name = "registration/verify_email_invalid.html"

    def get(self, request, uidb64, token):
        try:
            uid = force_str(urlsafe_base64_decode(uidb64))
            user = User.objects.get(pk=uid)
        except (TypeError, ValueError, OverflowError, User.DoesNotExist):
            user = None

        if user is None:
            return render(request, self.invalid_template_name, status=400)

        if user.email_verified:
            messages.info(request, "Your email is already verified — you can log in.")
            return redirect(reverse_lazy("login"))

        if not email_verification_token.check_token(user, token):
            return render(request, self.invalid_template_name, status=400)

        user.email_verified = True
        user.save(update_fields=["email_verified"])
        send_welcome_email(user.email, user.full_name)

        login(request, user)
        messages.success(request, "Your email is verified. Welcome to PathwayJobs!")
        if user.role == User.Role.EMPLOYER:
            return redirect(reverse_lazy("company-profile-edit"))
        return redirect(reverse_lazy("home"))


class ResendVerificationView(View):
    """A deliberately minimal escape hatch for an expired/lost
    verification email — same "never confirm whether an account exists"
    privacy convention this app already applies elsewhere (see e.g.
    students' public-profile 404s): the response is identical whether or
    not the address matched an unverified account."""

    template_name = "registration/resend_verification.html"

    def get(self, request):
        return render(request, self.template_name)

    def post(self, request):
        email = request.POST.get("email", "").strip()
        try:
            check_and_record(
                request,
                "resend_verification.attempt",
                identifier=email,
                **_RESEND_VERIFICATION_RATE_LIMIT,
            )
        except RateLimitExceeded:
            # Same generic message as the normal path — a distinct
            # "you're rate limited" response would itself leak whether
            # the address is close to some other signal; simplest to
            # keep the response identical either way.
            messages.success(
                request, "If that address needs verifying, we've just sent a new link."
            )
            return redirect(reverse_lazy("login"))
        user = User.objects.filter(email=email, email_verified=False).first()
        if user is not None:
            send_verification_email(user)
        messages.success(
            request, "If that address needs verifying, we've just sent a new link."
        )
        return redirect(reverse_lazy("login"))


class PasswordResetRequestView(View):
    """The "forgot password" request form. Same "never confirm whether an
    account exists" privacy convention as ResendVerificationView above —
    the response is identical whether or not the address matched an
    account."""

    template_name = "registration/password_reset_request.html"

    def get(self, request):
        return render(request, self.template_name, {"form": PasswordResetRequestForm()})

    def post(self, request):
        form = PasswordResetRequestForm(request.POST)
        if not form.is_valid():
            return render(request, self.template_name, {"form": form})

        email = form.cleaned_data["email"]
        try:
            check_and_record(
                request,
                "password_reset.attempt",
                identifier=email,
                **_PASSWORD_RESET_RATE_LIMIT,
            )
        except RateLimitExceeded:
            # Same generic message as the normal path, for the same reason
            # ResendVerificationView's rate-limit branch gives one: a
            # distinct "you're rate limited" response would itself leak
            # whether the address is close to some other signal.
            messages.success(
                request, "If that address has an account, we've sent a password reset link."
            )
            return redirect(reverse_lazy("login"))

        user = User.objects.filter(email__iexact=email).first()
        if user is not None:
            send_password_reset_email(user)
        messages.success(
            request, "If that address has an account, we've sent a password reset link."
        )
        return redirect(reverse_lazy("login"))


class PasswordResetConfirmView(View):
    """The link sent by send_password_reset_email. `uidb64`/`token` mirror
    VerifyEmailView's own decoding exactly — same base64-encoded pk, same
    kind of signed token, just Django's own PasswordResetTokenGenerator
    instead of this app's EmailVerificationTokenGenerator (see
    accounts/emails.py::send_password_reset_email for why). The actual
    new-password form is Django's own `SetPasswordForm`, unmodified — it
    already runs the same `validate_password` validators as every other
    password field in this app (see StudentRegistrationForm,
    EmployerRegistrationForm)."""

    template_name = "registration/password_reset_confirm.html"
    invalid_template_name = "registration/password_reset_invalid.html"

    def get(self, request, uidb64, token):
        user = self._get_user(uidb64)
        if user is None or not default_token_generator.check_token(user, token):
            return render(request, self.invalid_template_name, status=400)
        form = SetPasswordForm(user)
        return render(request, self.template_name, {"form": form})

    def post(self, request, uidb64, token):
        user = self._get_user(uidb64)
        if user is None or not default_token_generator.check_token(user, token):
            return render(request, self.invalid_template_name, status=400)

        form = SetPasswordForm(user, request.POST)
        if not form.is_valid():
            return render(request, self.template_name, {"form": form})

        form.save()
        messages.success(
            request, "Your password has been reset. You can now log in with it."
        )
        return redirect(reverse_lazy("login"))

    @staticmethod
    def _get_user(uidb64):
        try:
            uid = force_str(urlsafe_base64_decode(uidb64))
            return User.objects.get(pk=uid)
        except (TypeError, ValueError, OverflowError, User.DoesNotExist):
            return None


class MeView(APIView):
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request):
        return Response(UserSerializer(request.user).data)
