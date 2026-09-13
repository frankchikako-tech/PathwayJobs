from django import forms
from django.contrib.auth.password_validation import validate_password

from .models import User


class WebRegistrationForm(forms.ModelForm):
    """Browser-facing registration form for the same User model the JSON
    API uses (see RegisterSerializer). Role is deliberately limited to
    student/employer here too — admin accounts are never self-service."""

    password = forms.CharField(widget=forms.PasswordInput, validators=[validate_password])
    role = forms.ChoiceField(
        choices=[(User.Role.STUDENT, "Student"), (User.Role.EMPLOYER, "Employer")]
    )

    class Meta:
        model = User
        fields = ["username", "email", "password", "role"]

    def save(self, commit=True):
        user = super().save(commit=False)
        user.set_password(self.cleaned_data["password"])
        if commit:
            user.save()
        return user
