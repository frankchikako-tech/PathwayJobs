from django import forms

from .models import Employer


class EmployerProfileForm(forms.ModelForm):
    """Verification fields are deliberately absent from Meta.fields — this
    form can never set them no matter what's posted, mirroring the
    read-only enforcement in EmployerSerializer for the JSON API."""

    class Meta:
        model = Employer
        fields = [
            "name",
            "logo",
            "description",
            "website",
            "industry",
            "company_size",
            "location",
            "work_mode",
            "contact_email",
            "contact_phone",
        ]
        widgets = {
            "description": forms.Textarea(attrs={"rows": 4}),
        }
