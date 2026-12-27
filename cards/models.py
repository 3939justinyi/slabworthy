from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.utils import timezone

from . import real_grade


class Variant(models.TextChoices):
    """Printings of a card. Stored values are TCGdex's own variant names."""

    NORMAL = "normal", "Normal"
    HOLO = "holo", "Holo"
    REVERSE = "reverse", "Reverse Holo"
    FIRST_EDITION = "firstEdition", "1st Edition"
    W_PROMO = "wPromo", "W Promo"


class PokemonType(models.Model):
    """An energy type such as Fire or Water. A card can have several."""

    name = models.CharField(max_length=30, unique=True)

    class Meta:
        ordering = ["name"]
        verbose_name = "Pokémon type"

    def __str__(self):
        return self.name


class Card(models.Model):
    """Catalog data copied from TCGdex, shared by everyone who owns the card."""

    class Supertype(models.TextChoices):
        POKEMON = "Pokemon", "Pokémon"
        TRAINER = "Trainer", "Trainer"
        ENERGY = "Energy", "Energy"

    tcgdex_id = models.CharField("TCGdex ID", max_length=50, unique=True)
    name = models.CharField(max_length=200)
    set_id = models.CharField(max_length=50)
    set_name = models.CharField(max_length=200)
    number = models.CharField(max_length=20)
    rarity = models.CharField(max_length=50, blank=True)
    supertype = models.CharField(max_length=10, choices=Supertype)
    types = models.ManyToManyField(
        PokemonType, blank=True, related_name="cards", verbose_name="Pokémon types"
    )
    # TCGdex gives a base URL; a suffix such as /high.webp makes it an image.
    image_url = models.URLField(max_length=500, blank=True)

    class Meta:
        ordering = ["name", "tcgdex_id"]

    def __str__(self):
        return f"{self.name} ({self.set_name} #{self.number})"


class CollectionItem(models.Model):
    """Copies of one card, in one variant and condition, owned by one user."""

    class Condition(models.TextChoices):
        NEAR_MINT = "NM", "Near Mint"
        LIGHTLY_PLAYED = "LP", "Lightly Played"
        MODERATELY_PLAYED = "MP", "Moderately Played"
        HEAVILY_PLAYED = "HP", "Heavily Played"
        DAMAGED = "DMG", "Damaged"

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="collection_items",
    )
    card = models.ForeignKey(
        Card, on_delete=models.PROTECT, related_name="collection_items"
    )
    variant = models.CharField(max_length=20, choices=Variant)
    quantity = models.PositiveIntegerField(default=1, validators=[MinValueValidator(1)])
    condition = models.CharField(
        max_length=3, choices=Condition, default=Condition.NEAR_MINT
    )
    notes = models.TextField(blank=True)
    added_at = models.DateTimeField("date added", auto_now_add=True)

    class Meta:
        ordering = ["-added_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["user", "card", "variant", "condition"],
                name="unique_collection_item",
            ),
            models.CheckConstraint(
                condition=models.Q(quantity__gte=1),
                name="collection_item_quantity_at_least_1",
            ),
        ]

    @property
    def variant_words(self):
        """The variant as it reads after other words, such as "holo"."""
        name = self.get_variant_display()
        keeps_capitals = (Variant.FIRST_EDITION, Variant.W_PROMO)
        return name if self.variant in keeps_capitals else name.lower()

    def __str__(self):
        return (
            f"{self.quantity} x {self.card.name} "
            f"({self.get_variant_display()}, {self.get_condition_display()})"
        )


class FlawArea(models.TextChoices):
    """The parts of a card a grader looks at that a photo can't measure."""

    CORNERS = "corners", "Corners"
    EDGES = "edges", "Edges"
    SURFACE = "surface", "Surface"


CLEAN = "none"  # the answer that holds no grade back

# What can be picked for each area: (stored value, words on the button).
FLAW_ANSWERS = {
    FlawArea.CORNERS: [
        (CLEAN, "All sharp"),
        ("small", "1 or 2 whitened"),
        ("worn", "Worse"),
    ],
    FlawArea.EDGES: [
        (CLEAN, "None"),
        ("small", "A speck or two"),
        ("worn", "Easy to see"),
    ],
    FlawArea.SURFACE: [
        (CLEAN, "None"),
        ("line", "One faint print line"),
        ("scratch", "Light scratch"),
        ("dent", "Dent or crease"),
    ],
}


def _result_field(label):
    """Empty until that side of the card has been measured."""
    return models.FloatField(label, null=True, blank=True)


class CenteringCheck(models.Model):
    """Border widths measured from photos of one collection item's card, and
    what its owner saw by eye.

    Widths are in millimetres. A ratio is the wider border's share of the pair,
    so 55 means 55/45. Passing or failing isn't stored, because it depends on
    grading standards.
    """

    SIDES = ("front", "back")
    LABEL_LENGTH = 40

    item = models.ForeignKey(
        CollectionItem, on_delete=models.CASCADE, related_name="centering_checks"
    )
    checked_at = models.DateTimeField("date checked", auto_now_add=True)
    # One per opening of the check page, so its front and back share a row.
    visit = models.UUIDField()
    # Which copy this was, when an entry holds several.
    label = models.CharField(max_length=LABEL_LENGTH, blank=True)
    # Made-up numbers for the demo, not from photos. Pages say so.
    is_sample = models.BooleanField("sample numbers", default=False)

    front_left = _result_field("front left (mm)")
    front_right = _result_field("front right (mm)")
    front_top = _result_field("front top (mm)")
    front_bottom = _result_field("front bottom (mm)")
    front_left_right = _result_field("front left/right ratio")
    front_top_bottom = _result_field("front top/bottom ratio")

    back_left = _result_field("back left (mm)")
    back_right = _result_field("back right (mm)")
    back_top = _result_field("back top (mm)")
    back_bottom = _result_field("back bottom (mm)")
    back_left_right = _result_field("back left/right ratio")
    back_top_bottom = _result_field("back top/bottom ratio")

    # The self check. Empty until answered, and counted as clean until then.
    corners = models.CharField(
        max_length=10, blank=True, choices=FLAW_ANSWERS[FlawArea.CORNERS]
    )
    edges = models.CharField(
        max_length=10, blank=True, choices=FLAW_ANSWERS[FlawArea.EDGES]
    )
    surface = models.CharField(
        max_length=10, blank=True, choices=FLAW_ANSWERS[FlawArea.SURFACE]
    )

    class Meta:
        ordering = ["-checked_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["item", "visit"], name="unique_centering_check_visit"
            ),
        ]

    def __str__(self):
        return f"{self.item.card.name}, {self.checked_at:%Y-%m-%d %H:%M}"

    @property
    def answers(self):
        """{area: the picked answer, or "" if it hasn't been}."""
        return {area: getattr(self, area) for area in FlawArea.values}


class PriceSnapshot(models.Model):
    """The raw (ungraded) price of one variant of a card on one date."""

    card = models.ForeignKey(
        Card, on_delete=models.CASCADE, related_name="price_snapshots"
    )
    variant = models.CharField(max_length=20, choices=Variant)
    date = models.DateField()
    price_usd = models.DecimalField(
        "price (USD)",
        max_digits=10,
        decimal_places=2,
        validators=[MinValueValidator(0)],
    )

    class Meta:
        ordering = ["-date"]
        constraints = [
            models.UniqueConstraint(
                fields=["card", "variant", "date"], name="unique_price_snapshot"
            ),
            models.CheckConstraint(
                condition=models.Q(price_usd__gte=0),
                name="price_snapshot_price_not_negative",
            ),
        ]

    def __str__(self):
        return (
            f"{self.card.name} ({self.get_variant_display()}) "
            f"${self.price_usd} on {self.date}"
        )


class GradingCompany(models.TextChoices):
    """The grading companies, in the order the pages list them."""

    PSA = "PSA", "PSA"
    BECKETT = "Beckett", "Beckett"
    TAG = "TAG", "TAG"


def _limit_field(label, **kwargs):
    """A centering limit as the bigger share of the two borders."""
    return models.DecimalField(
        label,
        max_digits=4,
        decimal_places=1,
        validators=[MinValueValidator(50), MaxValueValidator(100)],
        **kwargs,
    )


class CenteringStandard(models.Model):
    """The most off-centre a card may be for one company's grade."""

    company = models.CharField(max_length=10, choices=GradingCompany)
    grade = models.DecimalField(
        max_digits=3,
        decimal_places=1,
        validators=[MinValueValidator(1), MaxValueValidator(10)],
    )
    front_limit = _limit_field("front limit")
    front_limit.help_text = "The bigger share: 55 means 55/45."
    # Beckett's 9.5 asks more of one direction than of the other.
    front_one_way_limit = _limit_field(
        "front limit one way",
        null=True,
        blank=True,
        help_text=(
            "Only if one of left to right and top to bottom must also meet a "
            "tighter limit. A limit of 50 is met by 52/48."
        ),
    )
    back_limit = _limit_field("back limit")
    source_url = models.URLField("source link", max_length=500)
    date_checked = models.DateField()

    class Meta:
        ordering = ["company", "-grade"]
        constraints = [
            models.UniqueConstraint(
                fields=["company", "grade"], name="unique_centering_standard"
            ),
        ]

    def __str__(self):
        return f"{self.company} {self.grade.normalize():f}"


class FlawRule(models.Model):
    """The best grade one company gives a card with a certain flaw."""

    company = models.CharField(max_length=10, choices=GradingCompany)
    area = models.CharField(max_length=10, choices=FlawArea)
    answer = models.CharField(
        max_length=10,
        help_text="corners and edges: small or worn. surface: line, scratch or dent.",
    )
    best_grade = models.DecimalField(
        max_digits=3,
        decimal_places=1,
        null=True,
        blank=True,
        validators=[MinValueValidator(1), MaxValueValidator(10)],
        help_text="Leave blank if it's below the lowest grade we list.",
    )
    reason = models.CharField(max_length=200)
    source_url = models.URLField("source link", max_length=500)
    date_checked = models.DateField()

    class Meta:
        ordering = ["company", "area", "answer"]
        constraints = [
            models.UniqueConstraint(
                fields=["company", "area", "answer"], name="unique_flaw_rule"
            ),
        ]

    def __str__(self):
        return f"{self.company} {self.area}: {self.answer_label}"

    @property
    def answer_label(self):
        """The words on the button that picks this flaw."""
        return dict(FLAW_ANSWERS.get(self.area, [])).get(self.answer, self.answer)

    def clean(self):
        flaws = [value for value, _ in FLAW_ANSWERS.get(self.area, []) if value != CLEAN]
        if self.area and self.answer not in flaws:
            raise ValidationError(
                {"answer": f"For {self.area}, use one of: {', '.join(flaws)}."}
            )


class GradingFee(models.Model):
    """What one company's service level costs, and what it will take."""

    company = models.CharField(max_length=10, choices=GradingCompany)
    service_level = models.CharField(max_length=50)
    fee = models.DecimalField(
        "fee per card (USD)",
        max_digits=8,
        decimal_places=2,
        validators=[MinValueValidator(0)],
    )
    max_card_value = models.DecimalField(
        "max card value (USD)",
        max_digits=10,
        decimal_places=2,
        null=True,
        blank=True,
        validators=[MinValueValidator(0)],
        help_text="Leave blank if there's no maximum.",
    )
    minimum_cards = models.PositiveIntegerField(
        default=1, validators=[MinValueValidator(1)]
    )
    members_only = models.BooleanField(
        default=False,
        help_text="The grading answers never pick a members' level.",
    )
    # Text, because companies give it as "45", "90 to 110" or "120 or more".
    turnaround = models.CharField("turnaround (business days)", max_length=30)
    is_open = models.BooleanField(
        "open", default=True, help_text="Untick while it's sold out."
    )
    source_url = models.URLField("source link", max_length=500)
    date_checked = models.DateField()

    class Meta:
        ordering = ["company", "fee"]
        constraints = [
            models.UniqueConstraint(
                fields=["company", "service_level"], name="unique_grading_fee"
            ),
        ]

    def __str__(self):
        return f"{self.company} {self.service_level}"


class GradedPrice(models.Model):
    """What one variant of a card sells for in one company's grade."""

    card = models.ForeignKey(
        Card, on_delete=models.CASCADE, related_name="graded_prices"
    )
    variant = models.CharField(max_length=20, choices=Variant)
    company = models.CharField(max_length=10, choices=GradingCompany)
    grade = models.DecimalField(max_digits=3, decimal_places=1)
    price_usd = models.DecimalField(
        "price (USD)",
        max_digits=10,
        decimal_places=2,
        validators=[MinValueValidator(0)],
    )
    sales = models.PositiveIntegerField("number of sales")
    # The day it was looked up, not the day of a sale.
    date = models.DateField()

    class Meta:
        ordering = ["-date", "company", "-grade"]
        constraints = [
            models.UniqueConstraint(
                fields=["card", "variant", "company", "grade", "date"],
                name="unique_graded_price",
            ),
        ]

    def __str__(self):
        return (
            f"{self.card.name} ({self.get_variant_display()}) "
            f"{self.company} {self.grade.normalize():f} ${self.price_usd}"
        )


class GradedPriceLookup(models.Model):
    """When a variant's graded prices were last looked up.

    Kept apart from the prices, so that a lookup which found none is remembered
    too and isn't paid for again.
    """

    card = models.ForeignKey(
        Card, on_delete=models.CASCADE, related_name="graded_lookups"
    )
    variant = models.CharField(max_length=20, choices=Variant)
    date = models.DateField()

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["card", "variant"], name="unique_graded_price_lookup"
            ),
        ]

    def __str__(self):
        return f"{self.card.name} ({self.get_variant_display()}) on {self.date}"


class RealGrade(models.Model):
    """The grade one check's card really got, and what the app had said.

    app_highest, app_lowest and outcome are worked out when the grade is saved,
    and again only if a different grade is saved, so a later change to a limit
    or a flaw rule can't rewrite an old result.
    """

    class Outcome(models.TextChoices):
        SAME = real_grade.SAME, "Same"
        LOWER = real_grade.LOWER, "Lower"
        HIGHER = real_grade.HIGHER, "Higher"

    centering_check = models.OneToOneField(
        CenteringCheck, on_delete=models.CASCADE, related_name="real_grade"
    )
    company = models.CharField(max_length=10, choices=GradingCompany)
    grade = models.DecimalField(
        "real grade",
        max_digits=3,
        decimal_places=1,
        null=True,
        blank=True,
        help_text="Leave blank if it's below the lowest grade we list.",
    )
    app_highest = models.DecimalField(
        "app's highest", max_digits=3, decimal_places=1, null=True, blank=True
    )
    app_lowest = models.DecimalField(
        "lowest grade listed", max_digits=3, decimal_places=1
    )
    outcome = models.CharField(max_length=6, choices=Outcome)
    saved_at = models.DateTimeField("date saved", default=timezone.now)

    class Meta:
        ordering = ["-saved_at", "-pk"]

    def __str__(self):
        return f"{self.centering_check}: {self.answer}"

    def clean(self):
        check = getattr(self, "centering_check", None)
        if check and (check.front_left is None or check.back_left is None):
            raise ValidationError(
                {"centering_check": "That check doesn't have both sides."}
            )
        listed = CenteringStandard.objects.filter(company=self.company)
        lowest = listed.aggregate(lowest=models.Min("grade"))["lowest"]
        if lowest is None or self.grade is None:
            return
        if self.grade not in real_grade.slab_grades(self.company, lowest):
            raise ValidationError(
                {"grade": f"{self.company} doesn't give that grade."}
            )

    @property
    def answer(self):
        """"PSA 9", or "Below PSA 7"."""
        words = real_grade.name(self.company, self.grade, self.app_lowest)
        return words[0].upper() + words[1:]

    @property
    def graded_words(self):
        """"Graded PSA 9", as the collection and a folded check say it."""
        return f"Graded {real_grade.name(self.company, self.grade, self.app_lowest)}"

    @property
    def app_said(self):
        """The app's highest grade, such as "PSA 10" or "below PSA 7"."""
        return real_grade.name(self.company, self.app_highest, self.app_lowest)

    @property
    def centering_only(self):
        """None of the three questions was answered, so the app went by the
        centering alone.
        """
        return not any(self.centering_check.answers.values())

    @property
    def chip(self):
        """The real grade on its own, "<7" if it was below what's listed."""
        if self.grade is None:
            return f"<{real_grade.number(self.app_lowest)}"
        return real_grade.number(self.grade)

    @property
    def sentence(self):
        return real_grade.sentence(
            self.company, self.grade, self.app_highest, self.app_lowest, self.outcome
        )


class DemoStart(models.Model):
    """One demo account made from one address, kept only for the hourly limit.

    It is separate from the account, which may be deleted well within the hour.
    """

    ip_address = models.GenericIPAddressField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        indexes = [models.Index(fields=["ip_address", "created_at"])]

    def __str__(self):
        return f"{self.ip_address} at {self.created_at:%Y-%m-%d %H:%M}"


class PhotoReading(models.Model):
    """One try at reading a card from a photo, for the daily limits and costs.

    The photo is never kept. A row outlives its user, because it was still paid
    for and still counts against the site's limit.
    """

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="photo_readings",
    )
    created_at = models.DateTimeField("time", auto_now_add=True, db_index=True)
    # Kept here because the account, and its name, may be deleted the same day.
    is_demo = models.BooleanField("demo account", default=False)
    model = models.CharField(max_length=50)
    # Empty if Claude never answered.
    input_tokens = models.PositiveIntegerField(null=True, blank=True)
    output_tokens = models.PositiveIntegerField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.model} at {self.created_at:%Y-%m-%d %H:%M}"
