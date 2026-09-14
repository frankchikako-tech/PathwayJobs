from django import forms

from .models import Application


class ApplicationForm(forms.ModelForm):
    class Meta:
        model = Application
        fields = ["cover_letter", "resume"]
        widgets = {
            "cover_letter": forms.Textarea(
                attrs={
                    "rows": 8,
                    "placeholder": "Tell the employer why you're a good fit for this opportunity.",
                }
            ),
        }
        labels = {
            "cover_letter": "Application message",
        }


class ApplicationNoteForm(forms.Form):
    text = forms.CharField(widget=forms.Textarea(attrs={"rows": 3}), label="Add a private note")
