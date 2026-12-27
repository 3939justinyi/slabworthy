"""Every read of a user's collection, and of the limits it's judged by.

Views call these; nothing here writes.
"""

from decimal import Decimal

from django.db.models import (
    Case,
    DecimalField,
    F,
    IntegerField,
    OuterRef,
    Q,
    Subquery,
    Sum,
    Value,
    When,
)

from .centering import EDGES, Centering
from .models import (
    Card,
    CenteringCheck,
    CenteringStandard,
    CollectionItem,
    FlawRule,
    GradedPrice,
    GradedPriceLookup,
    GradingFee,
    PokemonType,
    PriceSnapshot,
    RealGrade,
)

SORT_CHOICES = [
    ("newest", "Newest first"),
    ("price_high", "Price: high to low"),
    ("price_low", "Price: low to high"),
    ("condition", "Condition: Near Mint first"),
    ("card_type", "Card type: Pokémon, Trainer, Energy"),
]
# The same choices in a few words, for the control beside the List and Binder
# tabs.
SHORT_SORT_NAMES = {
    "newest": "Newest first",
    "price_high": "Highest price",
    "price_low": "Lowest price",
    "condition": "Condition",
    "card_type": "Card type",
}


def user_items(user):
    """The user's rows. Everything else starts here, so nobody sees another's."""
    return CollectionItem.objects.filter(user=user).select_related("card")


def _with_price(items):
    """Add .price and .price_date from the newest snapshot, or None for both."""
    latest = PriceSnapshot.objects.filter(
        card=OuterRef("card"), variant=OuterRef("variant")
    ).order_by("-date")
    return items.annotate(
        price=Subquery(latest.values("price_usd")[:1]),
        price_date=Subquery(latest.values("date")[:1]),
    )


def _position(field, values):
    """Sort by a value's place in a list instead of alphabetically."""
    return Case(
        # Q() matters: When() has its own "condition" argument.
        *[When(Q(**{field: v}), then=Value(i)) for i, v in enumerate(values)],
        output_field=IntegerField(),
    )


def _ordering(sort):
    if sort == "price_high":
        return F("price").desc(nulls_last=True)
    if sort == "price_low":
        return F("price").asc(nulls_last=True)
    if sort == "condition":
        # Condition and Supertype list their values in the order we want.
        return _position("condition", CollectionItem.Condition.values).asc()
    if sort == "card_type":
        return _position("card__supertype", Card.Supertype.values).asc()
    return F("added_at").desc()


def collection_items(
    user,
    *,
    search="",
    condition="",
    pokemon_type=None,
    min_price=None,
    max_price=None,
    sort="newest",
):
    """The main collection query. Empty arguments don't filter anything."""
    items = _with_price(user_items(user))
    if search:
        items = items.filter(card__name__icontains=search)
    if condition:
        items = items.filter(condition=condition)
    if pokemon_type:
        items = items.filter(card__types=pokemon_type)
    # A row with no price matches neither bound.
    if min_price is not None:
        items = items.filter(price__gte=min_price)
    if max_price is not None:
        items = items.filter(price__lte=max_price)
    # Name and ID break ties, so the order never shuffles between requests.
    return items.order_by(_ordering(sort), "card__name", "pk")


def value_of(items):
    """Total value of every priced copy in items, and the copies with no price.

    items is a queryset from collection_items, filtered or not.
    """
    totals = items.aggregate(
        total=Sum(
            F("price") * F("quantity"),
            output_field=DecimalField(max_digits=14, decimal_places=2),
        ),
        unpriced=Sum("quantity", filter=Q(price__isnull=True)),
    )
    return {
        "total": totals["total"] or Decimal("0.00"),
        "unpriced": totals["unpriced"] or 0,
    }


def collection_value(user):
    """value_of the user's whole collection."""
    return value_of(collection_items(user))


def collection_summary(user):
    """What the top of My Collection says about the whole collection, besides its
    total.

    entries: how many there are. newest_price_date: or None with no prices.
    value_bar: the three entries worth the most and then everything else, as
    percentages of the value, or None when fewer than four have a price.
    """
    items = list(collection_items(user, sort="price_high"))
    priced = [item for item in items if item.price is not None]
    summary = {
        "entries": len(items),
        "newest_price_date": max((item.price_date for item in priced), default=None),
        "value_bar": None,
    }
    # An entry is worth all its copies, so this isn't the order of the prices.
    worth = sorted(
        ((item.price * item.quantity, item.card.name) for item in priced),
        key=lambda entry: (-entry[0], entry[1]),
    )
    total = sum(value for value, _ in worth)
    if len(worth) < 4 or not total:
        return summary

    def percent(value):
        return float(round(100 * value / total, 1))

    summary["value_bar"] = {
        "top": [
            {"name": name, "percent": percent(value)} for value, name in worth[:3]
        ],
        "others": len(items) - 3,
        "others_percent": percent(total - sum(value for value, _ in worth[:3])),
    }
    return summary


def owned_types(user):
    """Pokémon types that appear in this collection, for the filter list."""
    return PokemonType.objects.filter(cards__collection_items__user=user).distinct()


def sample_checked_items(user, without):
    """The user's cards with a sample check that still asks its questions: not
    one with a real grade, and none of the cards whose TCGdex ID is in without.
    """
    checked = user_items(user).filter(
        centering_checks__is_sample=True,
        centering_checks__real_grade__isnull=True,
    )
    return checked.exclude(card__tcgdex_id__in=without).distinct().order_by(
        "card__name", "pk"
    )


def card_item(user, tcgdex_id):
    """The user's first row of one card, or None."""
    return user_items(user).filter(card__tcgdex_id=tcgdex_id).order_by("pk").first()


def graded_demo_items(user, photo_card_id, without):
    """The cards whose graded prices are kept for demo accounts to see.

    Those with sample checks, but for the cards whose TCGdex ID is in without,
    and the one with sample photos.
    """
    sampled = Q(centering_checks__is_sample=True) & ~Q(card__tcgdex_id__in=without)
    wanted = sampled | Q(card__tcgdex_id=photo_card_id)
    return user_items(user).filter(wanted).distinct().order_by("card__name", "pk")


def centering_check(item, visit):
    """The check saved from this opening of the page, or None.

    item must come from user_items, so this can't reach another user's check.
    """
    return CenteringCheck.objects.filter(item=item, visit=visit).first()


def newest_check(item):
    """The item's most recent check, or None."""
    return item.centering_checks.order_by("-checked_at", "-pk").first()


def saved_grade(check):
    """The RealGrade saved on a check, or None."""
    return getattr(check, "real_grade", None)


def real_grades(user):
    """The user's graded cards, newest first, each with its check and card."""
    return RealGrade.objects.filter(
        centering_check__item__user=user
    ).select_related("centering_check__item__card")


def has_checked(user):
    """Whether the user has a saved check of their own. Sample ones don't count."""
    return CenteringCheck.objects.filter(item__user=user, is_sample=False).exists()


def saved_centering(check, side):
    """One side of a saved check as a Centering, or None if it isn't there."""
    if check is None or getattr(check, f"{side}_left") is None:
        return None
    return Centering(**{edge: getattr(check, f"{side}_{edge}") for edge in EDGES})


def owned_variants():
    """{Card: {variants}} for every card in anyone's collection."""
    owned = {}
    items = CollectionItem.objects.select_related("card")
    for item in items.order_by("card__tcgdex_id"):
        owned.setdefault(item.card, set()).add(item.variant)
    return owned


def priced_variants(date):
    """{(card ID, variant)} that have a raw price from that day."""
    found = PriceSnapshot.objects.filter(date=date)
    return set(found.values_list("card_id", "variant"))


def centering_standards():
    """Every company's centering limits. They're the same for every user."""
    return list(CenteringStandard.objects.all())


def flaw_rules():
    """What every company allows a flawed card. They're the same for every user."""
    return list(FlawRule.objects.all())


def graded_lookup_date(card, variant):
    """The day these graded prices were last looked up, or None if never."""
    lookup = GradedPriceLookup.objects.filter(card=card, variant=variant).first()
    return lookup and lookup.date


def graded_prices(card, variant, date):
    """{(company, grade): GradedPrice} from that day's lookup."""
    found = GradedPrice.objects.filter(card=card, variant=variant, date=date)
    return {(price.company, price.grade): price for price in found}


def newest_full_checks(items):
    """{item ID: its newest check with both sides measured}, for items that have one.

    items must come from user_items.
    """
    found = CenteringCheck.objects.filter(
        item__in=[item.pk for item in items],
        front_left__isnull=False,
        back_left__isnull=False,
    ).select_related("real_grade")
    newest = {}
    for check in found.order_by("-checked_at", "-pk"):
        newest.setdefault(check.item_id, check)
    return newest


def graded_prices_since(items, date):
    """{(card ID, variant): {(company, grade): GradedPrice}} for the items' cards.

    Only each variant's last lookup counts, and only if it was on or after date.
    """
    lookup = GradedPriceLookup.objects.filter(
        card=OuterRef("card"), variant=OuterRef("variant")
    )
    found = GradedPrice.objects.filter(
        card__in=[item.card_id for item in items],
        date__gte=date,
        date=Subquery(lookup.values("date")[:1]),
    )
    saved = {}
    for price in found:
        by_grade = saved.setdefault((price.card_id, price.variant), {})
        by_grade[price.company, price.grade] = price
    return saved


def latest_price(card, variant):
    """The newest raw PriceSnapshot of a variant, or None."""
    return PriceSnapshot.objects.filter(card=card, variant=variant).first()


def grading_fees():
    """Every company's service levels. They're the same for every user."""
    return list(GradingFee.objects.all())


def centering_history(item):
    """The item's saved checks, newest first, each with both sides worked out.

    item must come from user_items.
    """
    return [
        {
            "check": check,
            "sides": [
                (side, saved_centering(check, side)) for side in CenteringCheck.SIDES
            ],
        }
        for check in item.centering_checks.select_related("real_grade").order_by(
            "-checked_at", "-pk"
        )
    ]
