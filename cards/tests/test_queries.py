import datetime
from decimal import Decimal

import pytest

from cards import queries
from cards.models import Card, CollectionItem, PokemonType, PriceSnapshot

TODAY = datetime.date(2026, 12, 7)


def add(user, name, *, price=None, condition="NM", quantity=1, types=(),
        supertype="Pokemon", variant="normal"):
    card, _ = Card.objects.get_or_create(
        tcgdex_id=name.lower(),
        defaults={"name": name, "set_id": "s", "set_name": "Set", "number": "1",
                  "supertype": supertype},
    )
    for type_name in types:
        card.types.add(PokemonType.objects.get_or_create(name=type_name)[0])
    if price is not None:
        PriceSnapshot.objects.create(
            card=card, variant=variant, date=TODAY, price_usd=Decimal(price)
        )
    return CollectionItem.objects.create(
        user=user, card=card, variant=variant, condition=condition, quantity=quantity
    )


def names(items):
    return [item.card.name for item in items]


@pytest.fixture
def user(django_user_model):
    return django_user_model.objects.create_user(username="ash")


@pytest.fixture
def collection(user):
    # Prices of 9, 10 and 100 would sort wrongly if compared as text.
    add(user, "Charizard", price="100.00", condition="LP", types=["Fire"])
    add(user, "Charmander", price="9.00", condition="DMG", types=["Fire"])
    add(user, "Pikachu", price="10.00", condition="NM", types=["Lightning"])
    add(user, "Potion", condition="HP", supertype="Trainer")  # no price
    add(user, "Water Energy", price="0.10", condition="MP", supertype="Energy")
    return user


def test_search_by_name(collection):
    assert names(queries.collection_items(collection, search="CHAR", sort="price_high")) == [
        "Charizard",
        "Charmander",
    ]


@pytest.mark.parametrize(
    "sort, expected",
    [
        ("price_high", ["Charizard", "Pikachu", "Charmander", "Water Energy", "Potion"]),
        ("price_low", ["Water Energy", "Charmander", "Pikachu", "Charizard", "Potion"]),
        # NM, LP, MP, HP, DMG: not alphabetical order.
        ("condition", ["Pikachu", "Charizard", "Water Energy", "Potion", "Charmander"]),
        # Pokémon, then Trainer, then Energy; by name within each.
        ("card_type", ["Charizard", "Charmander", "Pikachu", "Potion", "Water Energy"]),
        ("newest", ["Water Energy", "Potion", "Pikachu", "Charmander", "Charizard"]),
    ],
)
def test_sort(collection, sort, expected):
    assert names(queries.collection_items(collection, sort=sort)) == expected


@pytest.mark.parametrize(
    "filters, expected",
    [
        ({"min_price": Decimal("10")}, {"Charizard", "Pikachu"}),
        ({"max_price": Decimal("10")}, {"Charmander", "Pikachu", "Water Energy"}),
        ({"min_price": Decimal("9"), "max_price": Decimal("10")}, {"Charmander", "Pikachu"}),
        ({"min_price": Decimal("0")}, {"Charizard", "Charmander", "Pikachu", "Water Energy"}),
        ({"condition": "LP"}, {"Charizard"}),
    ],
)
def test_filter(collection, filters, expected):
    assert set(names(queries.collection_items(collection, **filters))) == expected


def test_filter_by_pokemon_type(collection):
    fire = PokemonType.objects.get(name="Fire")

    found = queries.collection_items(collection, pokemon_type=fire)

    assert sorted(names(found)) == ["Charizard", "Charmander"]


def test_price_is_the_latest_snapshot_for_that_variant(user):
    item = add(user, "Pikachu", price="10.00")
    for date, variant, price in [
        (TODAY - datetime.timedelta(days=1), "normal", "99.00"),  # older
        (TODAY + datetime.timedelta(days=1), "holo", "55.00"),  # other variant
    ]:
        PriceSnapshot.objects.create(
            card=item.card, variant=variant, date=date, price_usd=Decimal(price)
        )

    assert queries.collection_items(user).get().price == Decimal("10.00")


def test_value_counts_every_copy_and_reports_unpriced(user, django_user_model):
    add(user, "Pikachu", price="10.00", quantity=3)
    add(user, "Charmander", price="0.15", quantity=2)
    add(user, "Potion", quantity=4)
    other = django_user_model.objects.create_user(username="gary")
    add(other, "Blastoise", price="500.00")

    assert queries.collection_value(user) == {
        "total": Decimal("30.30"),
        "unpriced": 4,
    }


def test_value_of_an_empty_collection(user):
    assert queries.collection_value(user) == {"total": Decimal("0.00"), "unpriced": 0}


def test_owned_types_lists_only_this_users_types(collection, django_user_model):
    other = django_user_model.objects.create_user(username="gary")
    add(other, "Squirtle", types=["Water"])

    assert [t.name for t in queries.owned_types(collection)] == ["Fire", "Lightning"]
