import datetime
from decimal import Decimal

import pytest
from django.db import IntegrityError

from cards.models import (
    Card,
    CollectionItem,
    PokemonType,
    PriceSnapshot,
    Variant,
)


@pytest.fixture
def card(db):
    card = Card.objects.create(
        tcgdex_id="swsh3-136",
        name="Furret",
        set_id="swsh3",
        set_name="Darkness Ablaze",
        number="136",
        rarity="Uncommon",
        supertype=Card.Supertype.POKEMON,
        image_url="https://assets.tcgdex.net/en/swsh/swsh3/136",
    )
    card.types.add(PokemonType.objects.create(name="Colorless"))
    return card


def test_card(card):
    card.full_clean()

    assert str(card) == "Furret (Darkness Ablaze #136)"


def test_pokemon_type(card):
    fire = PokemonType.objects.create(name="Fire")
    colorless = PokemonType.objects.get(name="Colorless")
    card.types.add(fire)

    # A card with two types is found by either one.
    assert list(Card.objects.filter(types__name="Fire")) == [card]
    assert list(Card.objects.filter(types=colorless)) == [card]
    assert not Card.objects.filter(types__name="Water").exists()
    assert str(fire) == "Fire"

    with pytest.raises(IntegrityError):
        PokemonType.objects.create(name="Fire")


def test_collection_item(card, django_user_model):
    user = django_user_model.objects.create_user(username="ash")
    item = CollectionItem.objects.create(user=user, card=card, variant=Variant.REVERSE)

    assert item.quantity == 1
    assert item.condition == CollectionItem.Condition.NEAR_MINT
    assert item.added_at is not None
    assert str(item) == "1 x Furret (Reverse Holo, Near Mint)"

    # The same card, variant and condition must raise quantity, not add a row.
    with pytest.raises(IntegrityError):
        CollectionItem.objects.create(user=user, card=card, variant=Variant.REVERSE)


def test_price_snapshot(card):
    day = datetime.date(2026, 12, 7)
    snapshot = PriceSnapshot.objects.create(
        card=card, variant=Variant.NORMAL, date=day, price_usd=Decimal("0.26")
    )
    snapshot.refresh_from_db()

    assert snapshot.price_usd == Decimal("0.26")
    assert str(snapshot) == "Furret (Normal) $0.26 on 2026-12-07"

    # One price per card, variant and date.
    with pytest.raises(IntegrityError):
        PriceSnapshot.objects.create(
            card=card, variant=Variant.NORMAL, date=day, price_usd=Decimal("0.30")
        )
