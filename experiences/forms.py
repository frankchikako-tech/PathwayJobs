from django import forms

from opportunities.models import get_or_create_skill, parse_skill_names

from .models import ExperienceTask


class ExperienceTaskForm(forms.ModelForm):
    skills_input = forms.CharField(
        required=False,
        label="Skills",
        help_text="Comma-separated, e.g. Python, Communication.",
        widget=forms.TextInput,
    )

    class Meta:
        model = ExperienceTask
        fields = ["title", "description", "instructions", "due_date", "required"]
        widgets = {
            "description": forms.Textarea(attrs={"rows": 3}),
            "instructions": forms.Textarea(attrs={"rows": 4}),
            "due_date": forms.DateInput(attrs={"type": "date"}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance and self.instance.pk:
            self.fields["skills_input"].initial = ", ".join(
                s.name for s in self.instance.skills.all()
            )

    def save_skills(self, task):
        names = parse_skill_names(self.cleaned_data.get("skills_input", ""))
        task.skills.set([get_or_create_skill(n) for n in names])


class TaskSubmissionForm(forms.Form):
    text_response = forms.CharField(
        required=False, widget=forms.Textarea(attrs={"rows": 6}), label="Written response"
    )
    link_url = forms.URLField(
        required=False,
        label="Link (GitHub, deployed site, Drive document, portfolio, etc.)",
    )
