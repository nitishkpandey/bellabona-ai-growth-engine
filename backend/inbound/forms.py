from django import forms

from .models import Lead


class RequestForm(forms.ModelForm):
    class Meta:
        model = Lead
        fields = ("submission_key", "creative_id", "name", "company", "email", "headcount")
        labels = {
            "name": "Name",
            "company": "Unternehmen",
            "email": "E-Mail",
            "headcount": "Mitarbeitende am Standort",
        }
        help_texts = {"headcount": ""}
        widgets = {"submission_key": forms.HiddenInput, "creative_id": forms.HiddenInput}

    def validate_unique(self):
        """A repeated key is a retry, which save_submission handles."""
