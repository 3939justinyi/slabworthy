"""The grading answers for one card in a collection, spending as few credits as it can.

Saved graded prices are reused for a week. Only when there are none, or they're
older, is the card looked up again, by way of TCGdex for its TCGplayer product
ID. The rules that judge the prices are in cards/worth.py.
"""

from datetime import timedelta

from django.utils import timezone

from . import pricetracker, queries, tcgdex, worth
from .collection import save_graded_prices, save_price
from .models import CollectionItem

REUSE_FOR = timedelta(days=7)


class NoDemoLookups(Exception):
    """Nothing is saved, and this user may not spend credits."""


def estimate(item, ceilings, standards, order, *, may_look_up):
    """Each company's grading verdict on this card, best first, and its prices.

    ceilings is what grading.centering_ceilings returned, and order a
    worth.Order. Changing the order costs nothing: the saved prices are reused.
    Raises NoDemoLookups, or what pricetracker and tcgdex raise.
    """
    wanted = {}
    for ceiling in ceilings:
        ladder = sorted(
            (s.grade for s in standards if s.company == ceiling.company),
            reverse=True,
        )
        # The card's grade and the next one down, if it reaches any.
        wanted[ceiling.company] = (
            []
            if ceiling.grade is None
            else [grade for grade in ladder if grade <= ceiling.grade][:2]
        )
    if not any(wanted.values()):
        date, prices = None, {}  # nothing to price, so nothing to look up
    else:
        date = _fresh_date(item, standards, may_look_up)
        prices = queries.graded_prices(item.card, item.variant, date)
    # Read after the lookup, which saves today's raw price.
    raw = queries.latest_price(item.card, item.variant)
    fees = queries.grading_fees()
    verdicts = [
        worth.judge(
            company,
            tuple(_graded(grade, prices.get((company, grade))) for grade in grades),
            raw_price=raw.price_usd if raw else None,
            near_mint=item.condition == CollectionItem.Condition.NEAR_MINT,
            fees=fees,
            order=order,
        )
        for company, grades in wanted.items()
    ]
    return {"verdicts": worth.best_first(verdicts), "graded_date": date, "raw": raw}


def _graded(grade, saved):
    """A saved GradedPrice, or its absence, as the rules take it."""
    if saved is None:
        return worth.Graded(grade)
    return worth.Graded(grade, saved.price_usd, saved.sales)


def look_up_if_stale(item, standards, *, get_card=None):
    """Save graded prices for a card, unless they're less than a week old.

    For the commands that keep the sample cards' prices, which demo accounts
    then see. get_card fetches the TCGdex record, if not tcgdex.get_card.
    """
    _fresh_date(item, standards, may_look_up=True, get_card=get_card)


def _fresh_date(item, standards, may_look_up, get_card=None):
    """The date of the prices to show, looking them up if need be.

    They're reused for a week. Someone who may not cause a lookup gets the saved
    ones however old they are, and the page shows their date.
    """
    today = timezone.localdate()
    date = queries.graded_lookup_date(item.card, item.variant)
    if date and (not may_look_up or today - date < REUSE_FOR):
        return date
    if not may_look_up:
        raise NoDemoLookups
    _look_up(item, standards, get_card or tcgdex.get_card)
    return today


def _look_up(item, standards, get_card):
    """One lookup, saved for every variant of the card that it covers."""
    if not pricetracker.is_set_up():
        raise pricetracker.NotSetUp
    card_data = get_card(item.card.tcgdex_id)
    printed = tcgdex.available_variants(card_data)
    # TCGdex has just sent the raw prices too, so today's are saved. That also
    # fills in a card that had none.
    for variant in {item.variant, *printed}:
        save_price(item.card, card_data, variant)
    product = tcgdex.tcgplayer_id(card_data, item.variant)
    # With no product ID there's nothing to ask for. No credit is spent finding
    # that out, so it isn't remembered.
    if product is None:
        return
    record = pricetracker.lookup(product)
    for variant in {item.variant, *printed}:
        # Variants often share a product, and then this lookup answers for both.
        if tcgdex.tcgplayer_id(card_data, variant) == product:
            prices = pricetracker.graded_prices(
                record, variant, standards, only_variant=printed == [variant]
            )
            save_graded_prices(item.card, variant, prices)
