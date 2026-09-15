import string

from django import forms

from opportunities.models import get_or_create_skill, parse_skill_names

from .models import Assessment, AssessmentQuestion

OPTION_COUNT = 6
_OPTION_KEYS = list(string.ascii_lowercase[:OPTION_COUNT])


class AssessmentForm(forms.ModelForm):
    skills_input = forms.CharField(
        required=False,
        label="Skills demonstrated",
        help_text="Comma-separated, e.g. Python, Communication. Reuses your platform's existing "
        "skill list — this is descriptive only, it never changes a student's own skill list.",
        widget=forms.TextInput,
    )

    class Meta:
        model = Assessment
        fields = ["title", "instructions", "passing_score"]
        widgets = {
            "instructions": forms.Textarea(
                attrs={"rows": 5, "placeholder": "What should the candidate expect?"}
            ),
        }
        help_texts = {
            "passing_score": "Optional. Percentage (0-100) required to pass. Leave blank for no "
            "pass/fail threshold — just a score.",
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance and self.instance.pk:
            self.fields["skills_input"].initial = ", ".join(
                s.name for s in self.instance.skills.all()
            )

    def save_skills(self, assessment):
        names = parse_skill_names(self.cleaned_data.get("skills_input", ""))
        assessment.skills.set([get_or_create_skill(n) for n in names])


class AssessmentQuestionForm(forms.Form):
    """Hand-rolled rather than a ModelForm: `options`/`correct_keys` are
    JSON fields built from a fixed number of plain text/checkbox inputs
    (no JS-driven dynamic add/remove row needed) — see
    assessments/models.py for why the JSON shape looks the way it does."""

    question_type = forms.ChoiceField(choices=AssessmentQuestion.QuestionType.choices)
    text = forms.CharField(widget=forms.Textarea(attrs={"rows": 3}), label="Question")
    points = forms.IntegerField(min_value=1, initial=1)
    required = forms.BooleanField(required=False, initial=True)
    option_1 = forms.CharField(required=False, max_length=255, label="Option 1")
    correct_1 = forms.BooleanField(required=False, label="Correct")
    option_2 = forms.CharField(required=False, max_length=255, label="Option 2")
    correct_2 = forms.BooleanField(required=False, label="Correct")
    option_3 = forms.CharField(required=False, max_length=255, label="Option 3")
    correct_3 = forms.BooleanField(required=False, label="Correct")
    option_4 = forms.CharField(required=False, max_length=255, label="Option 4")
    correct_4 = forms.BooleanField(required=False, label="Correct")
    option_5 = forms.CharField(required=False, max_length=255, label="Option 5")
    correct_5 = forms.BooleanField(required=False, label="Correct")
    option_6 = forms.CharField(required=False, max_length=255, label="Option 6")
    correct_6 = forms.BooleanField(required=False, label="Correct")

    def __init__(self, *args, instance=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.instance = instance
        if instance is not None:
            self.fields["question_type"].initial = instance.question_type
            self.fields["text"].initial = instance.text
            self.fields["points"].initial = instance.points
            self.fields["required"].initial = instance.required
            for i, option in enumerate(instance.options[:OPTION_COUNT], start=1):
                self.fields[f"option_{i}"].initial = option.get("text", "")
                if option.get("key") in instance.correct_keys:
                    self.fields[f"correct_{i}"].initial = True

    def option_rows(self):
        """(option_field, correct_field) pairs, for the template to loop
        over rather than hard-coding six option_N/correct_N references."""
        return [(self[f"option_{i}"], self[f"correct_{i}"]) for i in range(1, OPTION_COUNT + 1)]

    def clean(self):
        cleaned = super().clean()
        qtype = cleaned.get("question_type")
        if qtype in AssessmentQuestion.AUTO_GRADED_TYPES:
            options = []
            correct_keys = []
            for i in range(1, OPTION_COUNT + 1):
                text = (cleaned.get(f"option_{i}") or "").strip()
                if not text:
                    continue
                key = _OPTION_KEYS[i - 1]
                options.append({"key": key, "text": text})
                if cleaned.get(f"correct_{i}"):
                    correct_keys.append(key)
            if len(options) < 2:
                self.add_error(None, "Provide at least two options.")
            if not correct_keys:
                self.add_error(None, "Mark at least one option as correct.")
            elif (
                qtype == AssessmentQuestion.QuestionType.MULTIPLE_CHOICE and len(correct_keys) != 1
            ):
                self.add_error(
                    None, "Multiple choice questions must have exactly one correct option."
                )
            cleaned["options"] = options
            cleaned["correct_keys"] = correct_keys
        else:
            cleaned["options"] = []
            cleaned["correct_keys"] = []
        return cleaned

    def save(self, assessment):
        data = self.cleaned_data
        if self.instance is None:
            question = AssessmentQuestion(assessment=assessment, order=assessment.questions.count())
        else:
            question = self.instance
        question.question_type = data["question_type"]
        question.text = data["text"]
        question.points = data["points"]
        question.required = data["required"]
        question.options = data["options"]
        question.correct_keys = data["correct_keys"]
        question.save()
        return question
