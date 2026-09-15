from django import forms

from .models import Opportunity, get_or_create_skill, parse_skill_names

__all__ = ["OpportunityForm", "get_or_create_skill", "parse_skill_names"]


class OpportunityForm(forms.ModelForm):
    """A single well-structured form rather than a multi-step wizard —
    section grouping is handled in the template, not by splitting this
    into multiple form classes. Required-skills/preferred-skills are
    plain comma-separated text inputs backed by a normalized Skill lookup
    table (see get_or_create_skill), not a full taxonomy UI."""

    required_skills_input = forms.CharField(
        required=False,
        label="Required skills",
        help_text="Comma-separated, e.g. Python, SQL, Communication",
        widget=forms.TextInput,
    )
    preferred_skills_input = forms.CharField(
        required=False,
        label="Preferred skills",
        help_text="Comma-separated",
        widget=forms.TextInput,
    )

    class Meta:
        model = Opportunity
        fields = [
            "opportunity_type",
            "title",
            "description",
            "work_mode",
            "location",
            "employment_type",
            "education_requirement",
            "education_notes",
            "experience_requirement",
            "compensation_type",
            "compensation_min",
            "compensation_max",
            "compensation_currency",
            "pay_period",
            "application_deadline",
            "openings",
            "expected_outcomes",
            "duration_weeks",
            "weekly_hours_estimate",
            "start_date",
            "end_date",
        ]
        widgets = {
            "description": forms.Textarea(attrs={"rows": 6}),
            "expected_outcomes": forms.Textarea(attrs={"rows": 3}),
            "application_deadline": forms.DateInput(attrs={"type": "date"}),
            "start_date": forms.DateInput(attrs={"type": "date"}),
            "end_date": forms.DateInput(attrs={"type": "date"}),
        }
        help_texts = {
            "openings": "For a Real-World Experience opportunity, this is the number of "
            "places available and is enforced when accepting applicants.",
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance and self.instance.pk:
            self.fields["required_skills_input"].initial = ", ".join(
                s.name for s in self.instance.required_skills.all()
            )
            self.fields["preferred_skills_input"].initial = ", ".join(
                s.name for s in self.instance.preferred_skills.all()
            )

    def clean_compensation_currency(self):
        value = self.cleaned_data.get("compensation_currency", "")
        return value.strip().upper()

    def clean(self):
        cleaned_data = super().clean()
        compensation_type = cleaned_data.get("compensation_type")
        currency = cleaned_data.get("compensation_currency")
        pay_period = cleaned_data.get("pay_period")

        if compensation_type == Opportunity.CompensationType.RANGE:
            if not currency:
                self.add_error("compensation_currency", "Currency is required for a pay range.")
            elif len(currency) != 3 or not currency.isalpha():
                self.add_error(
                    "compensation_currency", "Use a 3-letter currency code, e.g. USD, NGN, EUR."
                )
            if not pay_period:
                self.add_error("pay_period", "Pay period is required for a pay range.")

        return cleaned_data

    def save_skills(self, opportunity):
        """Call after `opportunity` has a primary key (i.e. after its own
        .save()) — M2M relations can't be set on an unsaved instance. The
        view is responsible for calling this; it's not automatic, because
        a brand-new opportunity needs `employer` assigned and saved first,
        before any M2M operation is possible."""
        required = [
            get_or_create_skill(n)
            for n in parse_skill_names(self.cleaned_data.get("required_skills_input", ""))
        ]
        preferred = [
            get_or_create_skill(n)
            for n in parse_skill_names(self.cleaned_data.get("preferred_skills_input", ""))
        ]
        opportunity.required_skills.set(required)
        opportunity.preferred_skills.set(preferred)
