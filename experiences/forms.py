from django import forms

from opportunities.models import get_or_create_skill, parse_skill_names

from .models import ExperienceEvaluation, ExperienceTask

RATING_CHOICES = [
    ("", "— Not rated —"),
    (1, "1 — Needs Significant Improvement"),
    (2, "2 — Developing"),
    (3, "3 — Meets Expectations"),
    (4, "4 — Strong"),
    (5, "5 — Exceptional"),
]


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


class ExperienceEvaluationForm(forms.ModelForm):
    """A DRAFT is deliberately allowed to be incomplete — every rating
    field is optional at the form level (`required=False`); the real
    "is this ready to submit" check lives server-side in
    ExperienceEvaluation.missing_fields_for_submission(), called from
    experiences/services.py::submit_evaluation, not duplicated here."""

    quality_of_work = forms.TypedChoiceField(
        choices=RATING_CHOICES,
        coerce=int,
        required=False,
        empty_value=None,
        label="Quality of Work",
    )
    reliability = forms.TypedChoiceField(
        choices=RATING_CHOICES, coerce=int, required=False, empty_value=None
    )
    communication = forms.TypedChoiceField(
        choices=RATING_CHOICES, coerce=int, required=False, empty_value=None
    )
    problem_solving = forms.TypedChoiceField(
        choices=RATING_CHOICES,
        coerce=int,
        required=False,
        empty_value=None,
        label="Problem Solving",
    )
    ability_to_learn = forms.TypedChoiceField(
        choices=RATING_CHOICES,
        coerce=int,
        required=False,
        empty_value=None,
        label="Ability to Learn",
    )
    deadline_management = forms.TypedChoiceField(
        choices=RATING_CHOICES,
        coerce=int,
        required=False,
        empty_value=None,
        label="Meeting Deadlines",
    )
    professionalism = forms.TypedChoiceField(
        choices=RATING_CHOICES, coerce=int, required=False, empty_value=None
    )
    overall_performance = forms.TypedChoiceField(
        choices=RATING_CHOICES,
        coerce=int,
        required=False,
        empty_value=None,
        label="Overall Performance",
    )

    class Meta:
        model = ExperienceEvaluation
        fields = [
            "quality_of_work",
            "reliability",
            "communication",
            "problem_solving",
            "ability_to_learn",
            "deadline_management",
            "professionalism",
            "overall_performance",
            "strengths",
            "areas_for_improvement",
            "overall_comments",
            "would_work_again",
            "would_consider_hiring",
        ]
        widgets = {
            "strengths": forms.Textarea(
                attrs={"rows": 3, "placeholder": "What did this student do particularly well?"}
            ),
            "areas_for_improvement": forms.Textarea(
                attrs={"rows": 3, "placeholder": "What could the student improve?"}
            ),
            "overall_comments": forms.Textarea(
                attrs={
                    "rows": 4,
                    "placeholder": "Summarize the student's performance during this experience.",
                }
            ),
        }
        labels = {
            "would_work_again": "Would you work with this student again?",
            "would_consider_hiring": "Would you consider hiring this student?",
        }
