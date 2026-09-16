from django import forms

from .models import Application, JobOffer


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


class JobOfferForm(forms.ModelForm):
    class Meta:
        model = JobOffer
        fields = [
            "offered_title",
            "compensation_amount",
            "compensation_currency",
            "compensation_period",
            "start_date",
            "expiration_date",
            "message",
        ]
        widgets = {
            "start_date": forms.DateInput(attrs={"type": "date"}),
            "expiration_date": forms.DateInput(attrs={"type": "date"}),
            "message": forms.Textarea(attrs={"rows": 4}),
        }
