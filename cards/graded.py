"""The grading answers for cards in a collection, spending as few credits as it can.

estimate() answers when a button on a card's page is tapped. Saved graded prices
are reused for a week; only when there are none, or they're older, is the card
looked up again, by way of TCGdex for its TCGplayer product ID. The rest never
look anything up: shown_unasked() answers as that page opens, recalculate() tries
other numbers, and add_grading_notes() marks the cards worth grading in My
Collection. All of them judge with _verdicts, so they can't disagree, and the
rules are in cards/worth.py.
"""

from dataclasses import dataclass
from datetime import timedelta

from django.utils import timezone

from . import grading, pricetracker, queries, tcgdex, worth
from .collection import save_graded_prices, save_price
from .models import CenteringCheck, CollectionItem

REUSE_FOR = timedelta(days=7)
NOTE_PRICES_FOR = timedelta(days=30)  # older ones aren't judged unasked


class NoDemoLookups(Exception):
    """Nothing is saved, and this user may not spend credits."""


def estimate(item, ceilings, standards, order, *, may_look_up):
    """Each company's grading verdict on this card, best first, and its prices.

    ceilings is what grading.highest_ceilings returned, and order a
    worth.Order. Raises NoDemoLookups, or what pricetracker and tcgdex raise.
    """
    wanted = _wanted_grades(ceilings, standards)
    date = None  # with nothing to price, there's nothing to look up
    if any(wanted.values()):
        date = _fresh_date(item, standards, may_look_up)
    return _answers(item, wanted, date, order)


def shown_unasked(item, ceilings, standards, *, any_age):
    """What a card's page says without a tap, or None if a button has to be.

    Those are the answers from prices saved in the last 30 days, the ones My
    Collection's notes go by. With any_age, which is for demo accounts, older
    ones count too.
    """
    if any(_wanted_grades(ceilings, standards).values()):
        date = queries.graded_lookup_date(item.card, item.variant)
        if date is None:
            return None
        if not any_age and timezone.localdate() - date > NOTE_PRICES_FOR:
            return None
    return recalculate(item, ceilings, standards, worth.Order())


def recalculate(item, ceilings, standards, order):
    """The answers from the saved prices alone, however old they are."""
    wanted = _wanted_grades(ceilings, standards)
    date = None
    if any(wanted.values()):
        date = queries.graded_lookup_date(item.card, item.variant)
    return _answers(item, wanted, date, order)


def are_old(date):
    """Whether prices from that day are due to be looked up again."""
    return timezone.localdate() - date >= REUSE_FOR


def _answers(item, wanted, date, order):
    """The verdicts from the prices saved on date, with what they rest on."""
    prices = queries.graded_prices(item.card, item.variant, date) if date else {}
    # Read after any lookup, which saves today's raw price.
    raw = queries.latest_price(item.card, item.variant)
    verdicts = _verdicts(
        item,
        wanted,
        prices,
        raw_price=raw.price_usd if raw else None,
        fees=queries.grading_fees(),
        order=order,
    )
    return {"verdicts": verdicts, "graded_date": date, "raw": raw}


@dataclass(frozen=True)
class Note:
    """What My Collection says about a card worth grading."""

    company: str
    only_as: str = ""  # such as "10", when only that grade makes it worth it


def add_grading_notes(items):
    """Set .grading_note on each item: a Note, or None for nothing to say. And
    .graded_as: such as "Graded PSA 9" if the card has been graded, else "".

    items come from queries.collection_items. An item is judged by its newest
    check with both sides, its self check included, and the graded prices saved
    for its card and variant, with the numbers the card's page starts with. If
    that check has a real grade there's nothing to judge. The number of queries
    doesn't grow with the number of items.
    """
    for item in items:
        item.grading_note = None
        item.graded_as = ""
    checks = queries.newest_full_checks(items)
    checked = []
    for item in items:
        if item.pk not in checks:
            continue
        if real := queries.saved_grade(checks[item.pk]):
            item.graded_as = real.graded_words
        else:
            checked.append(item)
    if not checked:
        return
    since = timezone.localdate() - NOTE_PRICES_FOR
    saved = queries.graded_prices_since(checked, since)
    standards = queries.centering_standards()
    rules = queries.flaw_rules()
    fees = queries.grading_fees()
    for item in checked:
        prices = saved.get((item.card_id, item.variant))
        if not prices:
            continue
        front, back = (
            queries.saved_centering(checks[item.pk], side)
            for side in CenteringCheck.SIDES
        )
        ceilings = grading.highest_ceilings(
            grading.centering_ceilings(front, back, item.card.supertype, standards),
            checks[item.pk].answers,
            rules,
            standards,
        )
        verdicts = _verdicts(
            item,
            _wanted_grades(ceilings, standards),
            prices,
            raw_price=item.price,
            fees=fees,
            order=worth.Order(),
        )
        item.grading_note = _note(verdicts[0])  # the answer the card's page leads with


def _note(verdict):
    """A Note for an encouraging answer, or None for any other."""
    if verdict.answer == worth.WORTH_IT:
        return Note(verdict.company)
    if verdict.answer.startswith(worth.ONLY_IF):
        allowed = verdict.grades[0].grade
        return Note(verdict.company, f"{allowed.normalize():f}")
    return None


def _wanted_grades(ceilings, standards):
    """{company: the grades to price}: the card's own and the next one down."""
    wanted = {}
    for ceiling in ceilings:
        ladder = sorted(
            (s.grade for s in standards if s.company == ceiling.company),
            reverse=True,
        )
        wanted[ceiling.company] = (
            []
            if ceiling.grade is None
            else [grade for grade in ladder if grade <= ceiling.grade][:2]
        )
    return wanted


def _verdicts(item, wanted, prices, *, raw_price, fees, order):
    """Each company's Verdict on one item, in the order the pages list them."""
    return worth.best_first(
        [
            worth.judge(
                company,
                tuple(_graded(grade, prices.get((company, grade))) for grade in grades),
                raw_price=raw_price,
                near_mint=item.condition == CollectionItem.Condition.NEAR_MINT,
                fees=fees,
                order=order,
            )
            for company, grades in wanted.items()
        ]
    )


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
    if date and (not may_look_up or not are_old(date)):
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
