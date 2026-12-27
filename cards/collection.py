"""Every change to a user's collection."""

from django.db import transaction
from django.db.models import F
from django.utils import timezone

from . import grading, queries, real_grade, tcgdex
from .centering import EDGES
from .models import (
    Card,
    CenteringCheck,
    CollectionItem,
    GradedPrice,
    GradedPriceLookup,
    PokemonType,
    PriceSnapshot,
    RealGrade,
)


def save_card(card_data):
    """The Card for a TCGdex record, created with its types if it's new."""
    rarity = card_data.get("rarity") or ""
    card, is_new = Card.objects.get_or_create(
        tcgdex_id=card_data["id"],
        defaults={
            "name": card_data["name"],
            "set_id": card_data["set"]["id"],
            "set_name": card_data["set"]["name"],
            "number": card_data["localId"],
            "rarity": "" if rarity == "None" else rarity,
            "supertype": card_data["category"],
            "image_url": card_data.get("image", ""),
        },
    )
    if is_new:
        for name in card_data.get("types") or []:
            card.types.add(PokemonType.objects.get_or_create(name=name)[0])
    return card


def save_price(card, card_data, variant):
    """Today's price snapshot for a variant, if TCGdex has a market price.

    Returns the price, or None if there wasn't one to save.
    """
    price = tcgdex.market_price(card_data, variant)
    if price is not None:
        PriceSnapshot.objects.update_or_create(
            card=card,
            variant=variant,
            date=timezone.localdate(),
            defaults={"price_usd": price},
        )
    return price


@transaction.atomic
def save_prices(card, card_data, variants):
    """Today's snapshots for several variants of a card, all saved or none.

    Returns how many of them had a price.
    """
    prices = [save_price(card, card_data, variant) for variant in variants]
    return sum(price is not None for price in prices)


@transaction.atomic
def save_graded_prices(card, variant, prices):
    """Today's lookup for a variant, remembered even when it found nothing.

    prices is a list of pricetracker.graded_prices' dicts.
    """
    today = timezone.localdate()
    GradedPriceLookup.objects.update_or_create(
        card=card, variant=variant, defaults={"date": today}
    )
    GradedPrice.objects.filter(card=card, variant=variant, date=today).delete()
    GradedPrice.objects.bulk_create(
        GradedPrice(card=card, variant=variant, date=today, **price)
        for price in prices
    )


@transaction.atomic
def add_to_collection(user, card_data, variant, condition, quantity):
    """Save everything for one added card, or nothing if any step fails.

    card_data is the TCGdex record, fetched before this function is called so
    that no transaction is held open while waiting on the network.
    """
    card = save_card(card_data)
    item, item_is_new = CollectionItem.objects.get_or_create(
        user=user,
        card=card,
        variant=variant,
        condition=condition,
        defaults={"quantity": quantity},
    )
    if not item_is_new:
        # The database does the addition, so two requests can't overwrite
        # each other.
        CollectionItem.objects.filter(pk=item.pk).update(
            quantity=F("quantity") + quantity
        )
    save_price(card, card_data, variant)
    return card


@transaction.atomic
def update_item(item, *, quantity, condition, notes):
    """Edit a row, merging it into another if the two would now match.

    Returns the row that survives.
    """
    match = (
        CollectionItem.objects.select_for_update()
        .filter(
            user=item.user,
            card=item.card,
            variant=item.variant,
            condition=condition,
        )
        .exclude(pk=item.pk)
        .first()
    )
    if match is None:
        item.quantity, item.condition, item.notes = quantity, condition, notes
        item.save(update_fields=["quantity", "condition", "notes"])
        return item

    match.quantity += quantity
    # Keep both sets of notes (once if identical) and the earlier date.
    match.notes = "\n".join(dict.fromkeys(n for n in [match.notes, notes] if n))
    match.added_at = min(match.added_at, item.added_at)
    match.save(update_fields=["quantity", "notes", "added_at"])
    # Deleting a row deletes its centering checks, so move them first.
    item.centering_checks.update(item=match)
    item.delete()
    return match


def save_centering(item, visit, side, found):
    """Save one side of a check, leaving the other side as it was."""
    names = (*EDGES, "left_right", "top_bottom")
    CenteringCheck.objects.update_or_create(
        item=item,
        visit=visit,
        defaults={f"{side}_{name}": getattr(found, name) for name in names},
    )


def save_sample_check(item, visit, front, back):
    """A made-up check for the demo, marked as one. front and back are Centering."""
    save_centering(item, visit, "front", front)
    save_centering(item, visit, "back", back)
    check = CenteringCheck.objects.get(item=item, visit=visit)
    check.is_sample = True
    check.save(update_fields=["is_sample"])
    return check


def save_answers(check, answers):
    """Save the self check's picked answers. answers is {area: answer}."""
    picked = {area: answer for area, answer in answers.items() if answer}
    for area, answer in picked.items():
        setattr(check, area, answer)
    check.save(update_fields=list(picked))


def save_label(check, label):
    check.label = label
    check.save(update_fields=["label"])


@transaction.atomic
def save_real_grade(check, company, grade):
    """Save the grade a check's card really got, and what the app says of it now.

    check has both sides. grade is one company gives, or None for below the
    lowest the app lists. Saving the grade that's already saved changes nothing,
    so an old result stays as it was.
    """
    saved = RealGrade.objects.select_for_update().filter(centering_check=check).first()
    if saved and (saved.company, saved.grade) == (company, grade):
        return saved
    standards = queries.centering_standards()
    front, back = (queries.saved_centering(check, side) for side in check.SIDES)
    ceilings = grading.highest_ceilings(
        grading.centering_ceilings(front, back, check.item.card.supertype, standards),
        check.answers,
        queries.flaw_rules(),
        standards,
    )
    said = next(ceiling for ceiling in ceilings if ceiling.company == company)
    listed = [s.grade for s in standards if s.company == company]
    found, _ = RealGrade.objects.update_or_create(
        centering_check=check,
        defaults={
            "company": company,
            "grade": grade,
            "app_highest": said.grade,
            "app_lowest": said.lowest,
            "outcome": real_grade.outcome(grade, said.grade, listed),
            "saved_at": timezone.now(),
        },
    )
    return found


def remove_real_grade(check):
    RealGrade.objects.filter(centering_check=check).delete()
