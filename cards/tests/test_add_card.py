from decimal import Decimal

import pytest
import requests
from django.urls import reverse

from cards.models import Card, CollectionItem, PriceSnapshot

ADD_URL = reverse("add_card", args=["swsh3-136"])


@pytest.fixture
def user(client, django_user_model):
    user = django_user_model.objects.create_user(username="ash")
    client.force_login(user)
    return user


def add(client, variant="normal", condition="NM", quantity=1, **extra):
    data = {"variant": variant, "condition": condition, "quantity": quantity}
    return client.post(ADD_URL, data | extra)


def test_adding_saves_card_types_item_and_price(client, user, fake_tcgdex):
    # An extra posted field must be ignored: card details come from TCGdex.
    response = add(client, quantity=2, name="Fake name")

    assert response.url == reverse("my_collection")
    card = Card.objects.get()
    assert (card.tcgdex_id, card.name, card.number) == ("swsh3-136", "Furret", "136")
    assert card.set_name == "Darkness Ablaze"
    assert [t.name for t in card.types.all()] == ["Colorless"]
    item = CollectionItem.objects.get()
    assert (item.user, item.variant, item.quantity) == (user, "normal", 2)
    assert PriceSnapshot.objects.get().price_usd == Decimal("0.26")


def test_adding_an_owned_card_increases_quantity(client, user, fake_tcgdex):
    add(client, quantity=2)
    add(client, quantity=3)

    assert CollectionItem.objects.get().quantity == 5
    assert Card.objects.count() == 1

    # A different condition is a separate row.
    add(client, condition="DMG")
    assert CollectionItem.objects.count() == 2


def test_second_snapshot_on_the_same_day_updates_the_first(
    client, user, fake_tcgdex, django_user_model
):
    add(client)
    fake_tcgdex.responses["cards/swsh3-136"]["pricing"]["tcgplayer"]["normal"][
        "marketPrice"
    ] = 0.31
    client.force_login(django_user_model.objects.create_user(username="gary"))
    add(client)

    assert PriceSnapshot.objects.get().price_usd == Decimal("0.31")
    assert CollectionItem.objects.count() == 2


def test_variant_with_no_price_is_added_without_a_snapshot(client, user, fake_tcgdex):
    prices = fake_tcgdex.responses["cards/swsh3-136"]["pricing"]["tcgplayer"]
    del prices["reverse-holofoil"]["marketPrice"]  # lowPrice is still there

    add(client, variant="reverse")

    assert CollectionItem.objects.get().variant == "reverse"
    assert not PriceSnapshot.objects.exists()


def test_form_offers_only_the_cards_variants(client, user, fake_tcgdex):
    response = client.get(ADD_URL)

    choices = response.context["form"].fields["variant"].choices
    assert [value for value, _ in choices] == ["normal", "reverse"]


@pytest.mark.parametrize(
    "bad", [{"variant": "holo"}, {"variant": "x"}, {"quantity": 0}]
)
def test_invalid_choices_are_rejected(client, user, fake_tcgdex, bad):
    response = add(client, **bad)

    assert response.status_code == 200
    assert response.context["form"].errors
    assert not Card.objects.exists()


def test_tcgdex_failure_saves_nothing(client, user, fake_tcgdex):
    fake_tcgdex.error = requests.ConnectionError()

    response = add(client)

    assert response.status_code == 503
    assert not Card.objects.exists()


def test_unknown_card_is_a_404(client, user, fake_tcgdex):
    assert client.get(reverse("add_card", args=["nope-1"])).status_code == 404


def test_failure_while_saving_rolls_everything_back(
    client, user, fake_tcgdex, monkeypatch
):
    def fail(**kwargs):
        raise RuntimeError("disk full")

    # The snapshot is the last write, after the card, types and item.
    monkeypatch.setattr(PriceSnapshot.objects, "update_or_create", fail)

    with pytest.raises(RuntimeError):
        add(client)

    assert not Card.objects.exists()
    assert not CollectionItem.objects.exists()


def test_search_results_show_card_details(client, user, fake_tcgdex):
    fake_tcgdex.responses["cards"] = [
        {
            "id": "swsh3-136",
            "localId": "136",
            "name": "Furret",
            "image": "https://assets.tcgdex.net/en/swsh/swsh3/136",
        }
    ]

    page = client.get(reverse("card_search"), {"name": "furret"}).content.decode()

    assert "Furret" in page
    assert "Darkness Ablaze · #136" in page
    assert "/swsh3/136/low.webp" in page
    assert ADD_URL in page


def test_search_failure_shows_a_message(client, user, fake_tcgdex):
    fake_tcgdex.error = requests.Timeout()

    response = client.get(reverse("card_search"), {"name": "furret"})

    assert response.status_code == 200
    assert "reach TCGdex" in response.content.decode()


@pytest.mark.parametrize(
    "url", [reverse("add_card_search"), reverse("card_search"), ADD_URL]
)
def test_add_card_pages_require_login(client, url):
    response = client.get(url)

    assert response.status_code == 302
    assert response.url.startswith(reverse("login"))
