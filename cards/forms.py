from django import forms

from .models import CollectionItem, Variant


class AddCardForm(forms.Form):
    """What the user chooses. Everything about the card comes from TCGdex."""

    variant = forms.ChoiceField()
    condition = forms.ChoiceField(choices=CollectionItem.Condition.choices)
    quantity = forms.IntegerField(min_value=1, max_value=999, initial=1)

    def __init__(self, *args, variants, **kwargs):
        super().__init__(*args, **kwargs)
        # Only this card's variants are offered, and only they pass validation.
        self.fields["variant"].choices = [(v.value, v.label) for v in variants]

    def clean_variant(self):
        return Variant(self.cleaned_data["variant"])
