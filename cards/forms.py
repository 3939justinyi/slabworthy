import io

from django import forms
from PIL import Image

from . import look, photo_rules, real_grade
from .models import (
    FLAW_ANSWERS,
    CenteringCheck,
    CollectionItem,
    FlawArea,
    GradingCompany,
    Variant,
)
from .queries import SHORT_SORT_NAMES, SORT_CHOICES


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
    """The search, sort and filter boxes and the List or Binder choice. Values
    arrive in the page's URL.
    """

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
    view = forms.ChoiceField(choices=[(v, v) for v in look.VIEWS], required=False)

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
            # The view changes how cards look, not which ones are shown.
            if name != "view" and value not in (None, "")
        }

    def sort_name(self):
        """The current sort in a few words. Call filters() first."""
        return SHORT_SORT_NAMES[self.cleaned_data.get("sort") or "newest"]


class EditItemForm(forms.Form):
    quantity = forms.IntegerField(min_value=1, max_value=99999)
    condition = forms.ChoiceField(choices=CollectionItem.Condition.choices)
    notes = forms.CharField(
        required=False, max_length=2000, widget=forms.Textarea(attrs={"rows": 4})
    )


def too_large_message():
    return (
        f"That photo is too large. The limit is {photo_rules.MAX_PHOTO_MB} MB "
        "per photo."
    )


class PhotoForm(forms.Form):
    """One side's photo. When valid, cleaned_data["photo"] is its bytes."""

    photo = forms.FileField(error_messages={"required": "Choose a photo first."})

    def clean_photo(self):
        upload = self.cleaned_data["photo"]
        if upload.size > photo_rules.MAX_PHOTO_MB * 1024 * 1024:
            raise forms.ValidationError(too_large_message())
        data = upload.read()
        too_many_pixels = forms.ValidationError(
            f"That photo has more than {photo_rules.MAX_MEGAPIXELS} megapixels."
        )
        try:
            # Reads only the header, so nothing big is decoded before the checks.
            # An iPhone's multi-picture (MPO) JPEG counts as a JPEG here.
            with Image.open(io.BytesIO(data), formats=["JPEG"]) as image:
                width, height = image.size
        except Image.DecompressionBombError:
            raise too_many_pixels
        except (OSError, SyntaxError, ValueError):
            raise forms.ValidationError(
                "Only JPEG photos can be checked. On an iPhone, take the photo "
                "here or pick it from your Photo Library, not from Files."
            )
        if width * height > photo_rules.MAX_MEGAPIXELS * 1_000_000:
            raise too_many_pixels
        # A thin strip would become enormous when resized to the working width.
        if max(width, height) > photo_rules.MAX_SIDE_RATIO * min(width, height):
            raise forms.ValidationError(
                "That picture is too long and narrow to be a photo of a card."
            )
        return data


class LabelForm(forms.Form):
    """The optional name of the copy a check was made on."""

    label = forms.CharField(max_length=CenteringCheck.LABEL_LENGTH, required=False)


class SelfCheckForm(forms.Form):
    """The self check's three questions. Any of them may be unanswered yet."""

    corners = forms.ChoiceField(
        choices=FLAW_ANSWERS[FlawArea.CORNERS], required=False
    )
    edges = forms.ChoiceField(choices=FLAW_ANSWERS[FlawArea.EDGES], required=False)
    surface = forms.ChoiceField(
        choices=FLAW_ANSWERS[FlawArea.SURFACE], required=False
    )


class OrderForm(forms.Form):
    """The numbers behind the grading answers: worth.Order's fields."""

    cards = forms.IntegerField(label="Cards in the order", min_value=1, max_value=1000)
    shipping = forms.DecimalField(
        label="Shipping for the whole order, both ways ($)",
        min_value=0,
        max_value=10000,
        decimal_places=2,
    )
    selling_fee = forms.DecimalField(
        label="Selling fee (%)", min_value=0, max_value=100, decimal_places=2
    )


def slab_choices(company, standards):
    """[(the form's value, words on the button, the grade)] for one company:
    every grade its slabs can carry, then "Lower".
    """
    lowest = min(s.grade for s in standards if s.company == company)
    grades = [
        (real_grade.number(grade), real_grade.number(grade), grade)
        for grade in real_grade.slab_grades(company, lowest)
    ]
    return [*grades, ("lower", "Lower", None)]


class RealGradeForm(forms.Form):
    """The grade on a slab. When valid, cleaned_data["grade"] is a number, or
    None for "Lower".
    """

    company = forms.ChoiceField(
        choices=GradingCompany.choices,
        error_messages={"required": "Pick the company."},
    )
    grade = forms.CharField(required=False)

    def __init__(self, *args, standards, **kwargs):
        super().__init__(*args, **kwargs)
        self.standards = standards

    def clean(self):
        company = self.cleaned_data.get("company")
        picked = self.cleaned_data.get("grade")
        if not company:
            return self.cleaned_data
        if not picked:
            raise forms.ValidationError("Pick the grade it got.")
        allowed = {
            value: grade for value, _, grade in slab_choices(company, self.standards)
        }
        if picked not in allowed:
            raise forms.ValidationError(f"{company} doesn't give that grade.")
        self.cleaned_data["grade"] = allowed[picked]
        return self.cleaned_data
