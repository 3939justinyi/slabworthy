"""Graded prices for one card in a collection, spending as few credits as it can.

Saved prices are reused for a week. Only when there are none, or they're older,
is the card looked up again, by way of TCGdex for its TCGplayer product ID.
"""

from datetime import timedelta

from django.utils import timezone

from . import pricetracker, queries, tcgdex
from .collection import save_graded_prices

REUSE_FOR = timedelta(days=7)


class NoDemoLookups(Exception):
    """Nothing fresh is saved, and this user may not spend credits."""


def price_rows(item, ceilings, standards, *, may_look_up):
    """For each company, the price at the card's grade and at the next one down.

    ceilings is what grading.centering_ceilings returned. A company whose lowest
    grade the card doesn't reach gets no rows. Raises NoDemoLookups, or what
    pricetracker and tcgdex raise.
    """
    wanted = {}
    for ceiling in ceilings:
        grades = sorted(
            (s.grade for s in standards if s.company == ceiling.company),
            reverse=True,
        )
        wanted[ceiling.company] = (
            []
            if ceiling.grade is None
            else [grade for grade in grades if grade <= ceiling.grade][:2]
        )
    if not any(wanted.values()):
        date, prices = None, {}  # nothing to price, so nothing to look up
    else:
        date = _fresh_date(item, standards, may_look_up)
        prices = queries.graded_prices(item.card, item.variant, date)
    return [
        {
            "company": company,
            "rows": [
                {
                    "grade": f"{grade.normalize():f}",
                    "price": prices.get((company, grade)),
                    "date": date,
                }
                for grade in grades
            ],
        }
        for company, grades in wanted.items()
    ]


def _fresh_date(item, standards, may_look_up):
    """The date of prices less than a week old, looking them up if need be."""
    today = timezone.localdate()
    date = queries.graded_lookup_date(item.card, item.variant)
    if date and today - date < REUSE_FOR:
        return date
    if not may_look_up:
        raise NoDemoLookups
    _look_up(item, standards)
    return today


def _look_up(item, standards):
    """One lookup, saved for every variant of the card that it covers."""
    if not pricetracker.is_set_up():
        raise pricetracker.NotSetUp
    card_data = tcgdex.get_card(item.card.tcgdex_id)
    product = tcgdex.tcgplayer_id(card_data, item.variant)
    # With no product ID there's nothing to ask for. No credit is spent finding
    # that out, so it isn't remembered.
    if product is None:
        return
    record = pricetracker.lookup(product)
    printed = tcgdex.available_variants(card_data)
    for variant in {item.variant, *printed}:
        # Variants often share a product, and then this lookup answers for both.
        if tcgdex.tcgplayer_id(card_data, variant) == product:
            prices = pricetracker.graded_prices(
                record, variant, standards, only_variant=printed == [variant]
            )
            save_graded_prices(item.card, variant, prices)
