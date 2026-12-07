from django import forms

from .models import CollectionItem, Variant
from .queries import SORT_CHOICES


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


class CollectionFilterForm(forms.Form):
    """The search, sort and filter boxes. Values arrive in the page's URL."""

    search = forms.CharField(label="Search by name", required=False)
    sort = forms.ChoiceField(choices=SORT_CHOICES, required=False)
    condition = forms.ChoiceField(
        choices=[("", "Any condition"), *CollectionItem.Condition.choices],
        required=False,
    )
    pokemon_type = forms.ModelChoiceField(
        label="Pokémon type",
        queryset=None,
        required=False,
        empty_label="Any type",
    )
    min_price = forms.DecimalField(label="Min price ($)", min_value=0, required=False)
    max_price = forms.DecimalField(label="Max price ($)", min_value=0, required=False)

    def __init__(self, *args, types, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["pokemon_type"].queryset = types
        self.fields["search"].widget = forms.TextInput(attrs={"type": "search"})

    def filters(self):
        """Arguments for queries.collection_items. Invalid values are dropped."""
        self.is_valid()
        return {
            name: value
            for name, value in self.cleaned_data.items()
            if value not in (None, "")
        }


class EditItemForm(forms.Form):
    quantity = forms.IntegerField(min_value=1, max_value=99999)
    condition = forms.ChoiceField(choices=CollectionItem.Condition.choices)
    notes = forms.CharField(
        required=False, max_length=2000, widget=forms.Textarea(attrs={"rows": 4})
    )
