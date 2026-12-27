"""Trying both photo features in the demo, with our photos of card 62.

Claude and the price APIs are faked. The centering check is real, and runs on the
committed photos.
"""

import base64
import copy
import uuid

import pytest
from django.contrib.auth.models import User
from django.core.management import call_command
from django.urls import reverse
from PIL import Image

from cards import claude, demo
from cards.models import CenteringCheck, CollectionItem, GradedPriceLookup, PhotoReading

from .conftest import FURRET
from .test_demo import start_demo
from .test_demo_grading import age_the_lookups
from .test_pricetracker import grade, record, tracker  # noqa: F401 (a fixture)
from .test_queries import add

pytestmark = pytest.mark.django_db

SIDES = ("front", "back")
BUTTON = "No card with you? Use our sample"
# What the check made of the two original photos.
ORIGINALS = {"front": (52.08, 50.99), "back": (50.37, 51.36)}


@pytest.fixture
def zamazenta(fake_tcgdex, tracker):  # noqa: F811
    """A sample collection of just Zamazenta, faked at both APIs."""
    card = copy.deepcopy(FURRET) | {
        "id": demo.PHOTO_CARD,
        "localId": "107",
        "name": "Zamazenta",
        "set": {"id": "30th", "name": "30th Celebration"},
        "variants": {"normal": True},
        "pricing": {
            "tcgplayer": {"holofoil": {"productId": 716500, "marketPrice": 0.22}}
        },
    }
    fake_tcgdex.responses[f"cards/{demo.PHOTO_CARD}"] = card
    fake_tcgdex.responses["cards"] = [
        {"id": demo.PHOTO_CARD, "localId": "107", "name": "Zamazenta"}
    ]
    fake_tcgdex.responses["sets"] = [
        {"id": "30th", "name": "30th Celebration", "cardCount": {"official": 128}}
    ]
    tracker.records[716500] = record("Holofoil", {"psa10": grade(12, 5)})
    return tracker


@pytest.fixture
def sample(zamazenta, monkeypatch):
    monkeypatch.setattr(demo, "SAMPLE_CARDS", [(demo.PHOTO_CARD, "normal", "NM", 1)])
    call_command("load_sample_collection", verbosity=0)
    return zamazenta


@pytest.fixture
def visitor(client, sample):
    return start_demo(client)


def item_of(user):
    return CollectionItem.objects.get(user=user, card__tcgdex_id=demo.PHOTO_CARD)


def shown(response):
    assert response.status_code == 200
    return " ".join(response.content.decode().replace("&#x27;", "'").split())


def use_sample(client, item, side, visit):
    url = reverse("centering_side", args=[item.pk, side])
    return client.post(url, {"visit": str(visit), "sample": "1"})


def read_sample(client):
    return client.post(reverse("card_from_photo"), {"sample": "1"})


def test_the_sample_collection_has_the_card_with_the_photos():
    assert (demo.PHOTO_CARD, "normal", "NM", 1) in demo.SAMPLE_CARDS
    assert demo.PHOTO_CARD == "30th-107"


@pytest.mark.parametrize("side", SIDES)
def test_the_copies_are_upright_and_1400_wide(side):
    with Image.open(demo.SAMPLE_PHOTOS / f"zamazenta_{side}.jpg") as photo:
        assert photo.width == 1400 and photo.height > photo.width


# Naming a card.


def test_only_a_demo_is_offered_the_sample_photo(client, visitor, fake_claude):
    page = shown(client.get(reverse("add_card_search")))

    assert f"{BUTTON} photo" in page
    assert '<input type="hidden" name="sample" value="1">' in page

    client.force_login(User.objects.create_user(username="ash"))
    assert BUTTON not in shown(client.get(reverse("add_card_search")))
    assert read_sample(client).status_code == 404
    assert not PhotoReading.objects.exists() and fake_claude.requests == []


# What's printed on the card in the sample photo.
PRINTED = {"name": "Zamazenta", "number": "107", "set_size": "128", "stamp": "30th"}


def test_the_sample_is_read_like_an_upload(client, visitor, fake_claude):
    fake_claude.reading |= PRINTED

    page = shown(read_sample(client))

    assert "Best match" in page
    assert reverse("add_card", args=[demo.PHOTO_CARD]) in page
    assert f"{BUTTON} photo" in page  # still there after the section is replaced
    sent = fake_claude.sent["messages"][0]["content"][0]["source"]["data"]
    prepared = claude.prepare_photo(demo.sample_photo("front"))
    assert base64.b64decode(sent) == prepared
    row = PhotoReading.objects.get()
    assert (row.user, row.is_demo, row.input_tokens) == (visitor, True, 5000)


def test_the_sample_counts_against_the_demos_limit(client, visitor, fake_claude):
    fake_claude.reading |= PRINTED

    for _ in range(3):
        assert "Best match" in shown(read_sample(client))

    assert "The demo can read 3 photos a day." in shown(read_sample(client))
    assert len(fake_claude.requests) == 3


# Checking centering.


def test_only_a_demos_zamazenta_has_the_sample_buttons(client, visitor):
    page = shown(client.get(reverse("centering", args=[item_of(visitor).pk])))
    for side in SIDES:
        assert f"{BUTTON} {side}</button>" in page

    other = add(visitor, "Pikachu")
    assert BUTTON not in shown(client.get(reverse("centering", args=[other.pk])))
    assert use_sample(client, other, "front", uuid.uuid4()).status_code == 404

    ash = User.objects.create_user(username="ash")
    client.force_login(ash)
    own = CollectionItem.objects.create(
        user=ash, card=item_of(visitor).card, variant="normal"
    )
    assert BUTTON not in shown(client.get(reverse("centering", args=[own.pk])))
    assert use_sample(client, own, "front", uuid.uuid4()).status_code == 404
    assert not CenteringCheck.objects.exists()


def test_the_sample_photos_get_the_real_check_and_a_grading_answer(client, visitor):
    item, visit = item_of(visitor), uuid.uuid4()

    pages = {side: shown(use_sample(client, item, side, visit)) for side in SIDES}

    for side, page in pages.items():
        assert "data:image/jpeg;base64," in page
        # Once a side is measured, its button gives way to Retake.
        assert BUTTON not in page and ">Retake<" in page
    check = CenteringCheck.objects.get(item=item)
    assert not check.is_sample  # measured, not made up
    for side, (left_right, top_bottom) in ORIGINALS.items():
        found = getattr(check, f"{side}_left_right"), getattr(check, f"{side}_top_bottom")
        assert found == pytest.approx((left_right, top_bottom), abs=0.5)

    # The sample's graded prices are fresh, so the answer needs no tap.
    assert "Is grading worth it?" in pages["back"]
    assert "Graded prices from" in pages["back"]
    assert "$12.00" in pages["back"]
    assert "Show graded prices" not in pages["back"]
    assert "sample-tag" not in shown(client.get(reverse("item", args=[item.pk])))


# Its graded prices.


def test_its_graded_prices_are_kept_like_the_sample_checks(sample):
    assert sample.calls == [716500]
    assert not CenteringCheck.objects.exists()  # it has no made-up check

    call_command("update_prices", verbosity=0)
    assert sample.calls == [716500]  # less than a week old

    age_the_lookups(7)
    call_command("update_prices", verbosity=0)
    assert sample.calls == [716500, 716500]
    assert GradedPriceLookup.objects.count() == 1


# The list on My Collection.


def test_a_demo_starts_with_things_to_try(client, visitor, settings):
    settings.CARD_ID_API_KEY = "test-card-key"

    page = shown(client.get(reverse("my_collection")))

    assert page.index('class="total-value"') < page.index("Things to try")
    assert page.index("Things to try") < page.index('name="search"')
    assert f'<a href="{reverse("add_card_search")}">Name a card from a photo</a>' in page
    centering = reverse("centering", args=[item_of(visitor).pk])
    assert f"<a href=\"{centering}\">Check Zamazenta's centering</a>" in page
    assert "Is grading worth it?" not in page  # no sample checks in this sample


def test_without_a_card_key_naming_is_left_off(client, visitor):
    page = shown(client.get(reverse("my_collection")))

    assert "Things to try" in page and "Name a card from a photo" not in page


def test_other_accounts_have_no_list(client, sample):
    client.force_login(User.objects.create_user(username="ash"))

    assert "Things to try" not in shown(client.get(reverse("my_collection")))
