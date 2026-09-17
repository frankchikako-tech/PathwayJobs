from django import forms

from .models import NotificationPreference


class NotificationPreferenceForm(forms.ModelForm):
    class Meta:
        model = NotificationPreference
        fields = [
            "applications_enabled",
            "assessments_enabled",
            "experiences_enabled",
            "evaluations_evidence_enabled",
            "account_enabled",
            "engagement_enabled",
            "saved_searches_enabled",
            "messaging_enabled",
            "moderation_enabled",
        ]
        widgets = {
            "applications_enabled": forms.CheckboxInput(),
            "assessments_enabled": forms.CheckboxInput(),
            "experiences_enabled": forms.CheckboxInput(),
            "evaluations_evidence_enabled": forms.CheckboxInput(),
            "account_enabled": forms.CheckboxInput(),
            "engagement_enabled": forms.CheckboxInput(),
            "saved_searches_enabled": forms.CheckboxInput(),
            "messaging_enabled": forms.CheckboxInput(),
            "moderation_enabled": forms.CheckboxInput(),
        }
