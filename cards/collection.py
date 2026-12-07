"""Saving a card to someone's collection."""

from django.db import transaction
from django.db.models import F
from django.utils import timezone

from . import tcgdex
from .models import Card, CollectionItem, PokemonType, PriceSnapshot


@transaction.atomic
def add_to_collection(user, card_data, variant, condition, quantity):
    """Save everything for one added card, or nothing if any step fails.

    card_data is the TCGdex record, fetched before this function is called so
    that no transaction is held open while waiting on the network.
    """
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

    price = tcgdex.market_price(card_data, variant)
    if price is not None:
        PriceSnapshot.objects.update_or_create(
            card=card,
            variant=variant,
            date=timezone.localdate(),
            defaults={"price_usd": price},
        )
    return card
