from django import forms

from opportunities.models import get_or_create_skill, parse_skill_names

from .models import Certification, Education, Experience, Project, StudentProfile, StudentSkill


class StudentProfileForm(forms.ModelForm):
    employment_interest = forms.MultipleChoiceField(
        choices=StudentProfile.EmploymentInterest.choices,
        required=False,
        widget=forms.CheckboxSelectMultiple,
    )

    class Meta:
        model = StudentProfile
        fields = [
            "headline",
            "about",
            "avatar",
            "country",
            "city",
            "linkedin_url",
            "github_url",
            "portfolio_url",
            "resume",
            "visibility",
            "is_discoverable",
            "allow_employer_contact",
            "work_mode_preference",
            "employment_interest",
            "availability",
            "preferred_locations",
        ]
        widgets = {"about": forms.Textarea(attrs={"rows": 5})}
        labels = {"is_discoverable": "Allow employers to discover my profile"}
        help_texts = {
            "visibility": "Public: anyone with your profile link can view it. Private: only you.",
            "is_discoverable": "Shows your profile in employer talent search. Only takes effect "
            "when visibility above is also set to Public.",
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance and self.instance.pk:
            self.fields["employment_interest"].initial = self.instance.employment_interest


class EducationForm(forms.ModelForm):
    class Meta:
        model = Education
        fields = [
            "institution",
            "program",
            "field_of_study",
            "start_date",
            "end_date",
            "currently_studying",
            "description",
        ]
        widgets = {
            "start_date": forms.DateInput(attrs={"type": "date"}),
            "end_date": forms.DateInput(attrs={"type": "date"}),
            "description": forms.Textarea(attrs={"rows": 3}),
        }

    def clean(self):
        cleaned_data = super().clean()
        instance = Education(
            start_date=cleaned_data.get("start_date"),
            end_date=cleaned_data.get("end_date"),
            currently_studying=cleaned_data.get("currently_studying", False),
        )
        try:
            instance.clean()
        except forms.ValidationError as exc:
            self.add_error(None, exc)
        return cleaned_data


class _SkillsInputMixin(forms.ModelForm):
    """Shared by Project/Experience: a single comma-separated text input
    backed by the same normalized Skill lookup opportunities/models.py
    uses, not a picker widget."""

    skills_used_input = forms.CharField(
        required=False, label="Skills used", help_text="Comma-separated, e.g. Python, Figma, Excel"
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance and self.instance.pk:
            self.fields["skills_used_input"].initial = ", ".join(
                s.name for s in self.instance.skills_used.all()
            )

    def save_skills(self, instance):
        names = parse_skill_names(self.cleaned_data.get("skills_used_input", ""))
        instance.skills_used.set([get_or_create_skill(n) for n in names])


class ProjectForm(_SkillsInputMixin):
    class Meta:
        model = Project
        fields = [
            "title",
            "description",
            "role",
            "start_date",
            "end_date",
            "is_current",
            "project_url",
            "github_url",
            "image",
        ]
        widgets = {
            "start_date": forms.DateInput(attrs={"type": "date"}),
            "end_date": forms.DateInput(attrs={"type": "date"}),
            "description": forms.Textarea(attrs={"rows": 4}),
        }

    def clean(self):
        cleaned_data = super().clean()
        instance = Project(
            start_date=cleaned_data.get("start_date"),
            end_date=cleaned_data.get("end_date"),
            is_current=cleaned_data.get("is_current", False),
        )
        try:
            instance.clean()
        except forms.ValidationError as exc:
            self.add_error(None, exc)
        return cleaned_data


class ExperienceForm(_SkillsInputMixin):
    class Meta:
        model = Experience
        fields = [
            "job_title",
            "organization",
            "employment_type",
            "location",
            "start_date",
            "end_date",
            "is_current",
            "description",
        ]
        widgets = {
            "start_date": forms.DateInput(attrs={"type": "date"}),
            "end_date": forms.DateInput(attrs={"type": "date"}),
            "description": forms.Textarea(attrs={"rows": 4}),
        }

    def clean(self):
        cleaned_data = super().clean()
        instance = Experience(
            start_date=cleaned_data.get("start_date"),
            end_date=cleaned_data.get("end_date"),
            is_current=cleaned_data.get("is_current", False),
        )
        try:
            instance.clean()
        except forms.ValidationError as exc:
            self.add_error(None, exc)
        return cleaned_data


class CertificationForm(forms.ModelForm):
    class Meta:
        model = Certification
        fields = [
            "name",
            "issuing_organization",
            "issue_date",
            "expiration_date",
            "credential_id",
            "credential_url",
        ]
        widgets = {
            "issue_date": forms.DateInput(attrs={"type": "date"}),
            "expiration_date": forms.DateInput(attrs={"type": "date"}),
        }

    def clean(self):
        cleaned_data = super().clean()
        issue_date = cleaned_data.get("issue_date")
        expiration_date = cleaned_data.get("expiration_date")
        if issue_date and expiration_date and expiration_date < issue_date:
            self.add_error("expiration_date", "Expiration date cannot be before the issue date.")
        return cleaned_data


class StudentSkillForm(forms.Form):
    """Deliberately a plain Form, not a ModelForm — the user types a skill
    name (free text, resolved via get_or_create_skill), not an FK picker."""

    skill_name = forms.CharField(max_length=100, label="Skill")
    proficiency = forms.ChoiceField(choices=StudentSkill.Proficiency.choices)
