from django import forms
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError

from . import services
from .emails import send_welcome_email
from .models import User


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
            send_welcome_email(user.email, user.full_name)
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
