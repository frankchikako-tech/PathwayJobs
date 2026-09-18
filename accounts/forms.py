from django import forms
from django.contrib.auth.forms import AuthenticationForm
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.utils.translation import gettext_lazy as _

from . import services
from .emails import send_verification_email
from .models import User


class EmailVerifiedAuthenticationForm(AuthenticationForm):
    """The web login form (see pathwayjobs/urls.py's `login` route) —
    Django's own `AuthenticationForm` with two changes: login is by
    email, not username (see accounts/backends.py::EmailAuthBackend for
    why this form still submits it under the field name `username` —
    that's Django's internal convention, not what the user sees, which
    is the relabeled/re-typed field below), and the one extra check in
    `confirm_login_allowed`, the exact hook Django's own docs describe
    for adding conditions beyond "is this account active" (which
    `is_active` already means something else for in this app — account
    suspension, see accounts/services.py::suspend_user — so this is
    deliberately a second, independent check, not a repurposing of that
    one). Staff accounts are exempt: there is no public, email-
    verification-driven flow for how one of those gets created, so there
    is nothing for them to have verified.

    `error_messages["invalid_login"]` also needs overriding here: Django's
    default fills in %(username)s from the *model* field's verbose_name
    (self.username_field, set from UserModel.USERNAME_FIELD, which is
    still "username" — see accounts/backends.py::EmailAuthBackend's
    docstring for why that doesn't change), not from the form label above,
    so without this override a wrong password would still be reported as
    a wrong "username" even though the field the user typed into is
    labeled and typed as an email address."""

    error_messages = {
        **AuthenticationForm.error_messages,
        "invalid_login": _(
            "Please enter a correct email and password. Note that both "
            "fields may be case-sensitive."
        ),
    }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        username_field = self.fields["username"]
        username_field.label = "Email"
        username_field.widget.input_type = "email"
        username_field.widget.attrs["autocomplete"] = "email"

    def confirm_login_allowed(self, user):
        super().confirm_login_allowed(user)
        if not user.email_verified and not user.is_staff:
            raise ValidationError(
                "Please verify your email address before logging in. "
                "Check your inbox for the verification link we sent when you registered.",
                code="email_not_verified",
            )


class PasswordResetRequestForm(forms.Form):
    """The "forgot password" request form (accounts/views.py::
    PasswordResetRequestView) — just the email to look up. The actual
    new-password step reuses Django's own `SetPasswordForm` as-is (see
    PasswordResetConfirmView) rather than reinventing password
    confirmation/validation here."""

    email = forms.EmailField(label="Email")


class EmployerRegistrationForm(forms.ModelForm):
    """Browser-facing employer registration — unchanged by Phase 4.2's
    student-registration rework (see ARCHITECTURE.md's "Student
    Registration & Username Generation" for why that phase deliberately
    left this form alone). Still collects a manually-chosen username, the
    same as every employer account created before this phase."""

    password = forms.CharField(widget=forms.PasswordInput, validators=[validate_password])

    class Meta:
        model = User
        fields = ["username", "email", "password"]

    def save(self, commit=True):
        user = super().save(commit=False)
        user.role = User.Role.EMPLOYER
        user.set_password(self.cleaned_data["password"])
        if commit:
            user.save()
            send_verification_email(user)
        return user


class StudentRegistrationForm(forms.Form):
    """Browser-facing student registration — collects a name instead of a
    username (see accounts/services.py::create_student_user for where the
    username is actually generated, server-side only; there is
    deliberately no `username` field anywhere on this form). Plain
    `forms.Form`, not a `ModelForm`, since the thing this form collects
    (first/middle/last name + a password *and* its confirmation) doesn't
    map one-to-one onto `User` fields — `create_student_user` is what
    actually builds the model instance."""

    first_name = forms.CharField(max_length=150, label="First name")
    middle_name = forms.CharField(max_length=150, label="Middle name", required=False)
    last_name = forms.CharField(max_length=150, label="Last name")
    email = forms.EmailField(label="Email")
    password = forms.CharField(
        widget=forms.PasswordInput, validators=[validate_password], label="Password"
    )
    password_confirm = forms.CharField(widget=forms.PasswordInput, label="Confirm password")

    def clean_email(self):
        email = self.cleaned_data["email"]
        if User.objects.filter(email=email).exists():
            raise ValidationError("An account with this email already exists.")
        return email

    def clean(self):
        cleaned_data = super().clean()
        password = cleaned_data.get("password")
        password_confirm = cleaned_data.get("password_confirm")
        if password and password_confirm and password != password_confirm:
            self.add_error("password_confirm", "Passwords don't match.")
        return cleaned_data

    def save(self):
        return services.create_student_user(
            first_name=self.cleaned_data["first_name"].strip(),
            middle_name=self.cleaned_data.get("middle_name", "").strip(),
            last_name=self.cleaned_data["last_name"].strip(),
            email=self.cleaned_data["email"],
            password=self.cleaned_data["password"],
        )
