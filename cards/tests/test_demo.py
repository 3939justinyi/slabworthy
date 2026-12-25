from datetime import timedelta
from decimal import Decimal

import pytest
import requests
from django.contrib.auth.models import User
from django.core.management import CommandError, call_command
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from cards import demo, tcgdex
from cards.models import Card, CollectionItem, DemoStart, PriceSnapshot

from .test_queries import add


@pytest.fixture
def sample(db):
    """A small sample collection, made without TCGdex."""
    owner = User.objects.create(username=demo.SAMPLE_USERNAME, is_active=False)
    add(owner, "Pikachu", price="10.00", quantity=3)
    add(owner, "Charizard", price="100.00", condition="LP")
    return owner


def start_demo(client):
    response = client.post(reverse("start_demo"))
    assert response.url == reverse("my_collection")
    return User.objects.get(pk=client.session["_auth_user_id"])


def rows(user):
    return sorted(
        (i.card.name, i.variant, i.condition, i.quantity)
        for i in user.collection_items.all()
    )


# Landing page


def test_visitor_sees_the_landing_page(client, db):
    page = client.get("/").content.decode()

    assert "Know what your Pokémon cards are worth" in page
    assert "see whether grading at PSA, Beckett or TAG is worth the fee" in page
    assert (
        "names a card from a photo, measures its centering and tells you if "
        "grading is worth the fee" in page
    )
    assert "Photograph a card's front to find it" in page
    assert "Coming soon" not in page
    assert f'<form method="post" action="{reverse("start_demo")}">' in page
    assert f'href="{reverse("signup")}"' in page
    assert f'href="{reverse("login")}"' in page
    assert f'href="{reverse("start_demo")}"' not in page
    assert not User.objects.exists()


def test_logged_in_user_goes_to_their_collection(client, django_user_model):
    client.force_login(django_user_model.objects.create_user(username="ash"))

    assert client.get("/").url == reverse("my_collection")


# Making a demo account. No fake TCGdex here: any call would fail the test.


def test_demo_account_gets_a_copy_of_the_sample(client, sample):
    user = start_demo(client)

    assert user.username.startswith("demo:")
    assert not user.has_usable_password()
    assert rows(user) == rows(sample)
    page = client.get(reverse("my_collection")).content.decode()
    assert "changes disappear after a day" in page
    assert f'<a href="{reverse("signup")}">Sign up</a>' in page


def test_get_cannot_create_a_demo_account(client, sample):
    assert client.get(reverse("start_demo")).status_code == 405
    assert User.objects.count() == 1


def test_post_without_the_csrf_token_cannot_either(sample):
    response = Client(enforce_csrf_checks=True).post(reverse("start_demo"))

    assert response.status_code == 403
    assert User.objects.count() == 1


def test_no_empty_demo_before_the_sample_is_loaded(client, db):
    response = client.post(reverse("start_demo"), follow=True)

    assert "demo isn&#x27;t ready yet" in response.content.decode()
    assert not User.objects.exists()


def test_regular_accounts_have_no_banner(client, django_user_model):
    client.force_login(django_user_model.objects.create_user(username="ash"))

    page = client.get(reverse("my_collection")).content.decode()

    assert "demo account" not in page


def test_signing_up_from_the_demo_makes_a_separate_account(client, sample):
    start_demo(client)
    password = "a-long-test-passphrase-42"

    client.post(
        reverse("signup"),
        {"username": "misty", "password1": password, "password2": password},
    )

    assert client.session["_auth_user_id"] == str(User.objects.get(username="misty").pk)


@pytest.mark.parametrize("name", ["demo:mine", demo.SAMPLE_USERNAME])
def test_nobody_can_sign_up_with_a_reserved_name(client, db, name):
    password = "a-long-test-passphrase-42"

    response = client.post(
        reverse("signup"),
        {"username": name, "password1": password, "password2": password},
    )

    assert "username" in response.context["form"].errors


# Isolation


def test_demo_accounts_do_not_see_or_change_each_others_cards(sample):
    first, second = Client(), Client()
    first_user, second_user = start_demo(first), start_demo(second)
    original = rows(sample)
    pikachu = first_user.collection_items.get(card__name="Pikachu")
    charizard = first_user.collection_items.get(card__name="Charizard")

    first.post(
        reverse("item", args=[pikachu.pk]),
        {"quantity": 99, "condition": "DMG", "notes": "mine"},
    )
    first.post(reverse("remove_item", args=[charizard.pk]))

    assert rows(first_user) == [("Pikachu", "normal", "DMG", 99)]
    assert rows(second_user) == original
    assert rows(sample) == original
    assert rows(start_demo(Client())) == original  # the next visitor
    page = second.get(reverse("my_collection")).content.decode()
    assert "Quantity: 99" not in page
    assert second.get(reverse("item", args=[pikachu.pk])).status_code == 404


# Cleanup


def test_making_a_demo_deletes_only_demo_accounts_over_a_day_old(sample):
    old, recent = start_demo(Client()), start_demo(Client())
    regular = User.objects.create_user(username="ash")
    long_ago = timezone.now() - timedelta(days=1, minutes=1)
    User.objects.filter(pk__in=[old.pk, regular.pk, sample.pk]).update(
        date_joined=long_ago
    )
    User.objects.filter(pk=recent.pk).update(
        date_joined=timezone.now() - timedelta(hours=23)
    )

    new = start_demo(Client())

    assert set(User.objects.values_list("pk", flat=True)) == {
        recent.pk,
        regular.pk,
        sample.pk,
        new.pk,
    }
    assert not CollectionItem.objects.filter(user_id=old.pk).exists()
    assert Card.objects.count() == 2  # shared cards stay


# The management command


@pytest.fixture
def two_card_sample(fake_tcgdex, monkeypatch):
    monkeypatch.setattr(
        demo,
        "SAMPLE_CARDS",
        [("swsh3-136", "normal", "NM", 3), ("swsh3-136", "reverse", "LP", 1)],
    )
    monkeypatch.setattr(tcgdex.time, "sleep", lambda seconds: None)
    return fake_tcgdex


def test_rerunning_the_command_refreshes_prices_without_duplicates(
    db, two_card_sample
):
    call_command("load_sample_collection", verbosity=0)
    prices = two_card_sample.responses["cards/swsh3-136"]["pricing"]["tcgplayer"]
    prices["normal"]["marketPrice"] = 0.50
    call_command("load_sample_collection", verbosity=0)

    owner = User.objects.get(username=demo.SAMPLE_USERNAME)
    assert not owner.is_active and not owner.has_usable_password()
    assert (User.objects.count(), Card.objects.count()) == (1, 1)
    assert [q for *_, q in rows(owner)] == [3, 1]  # normal, then reverse
    assert PriceSnapshot.objects.count() == 2
    assert PriceSnapshot.objects.get(variant="normal").price_usd == Decimal("0.50")


def test_command_removes_entries_dropped_from_the_list(db, two_card_sample, monkeypatch):
    call_command("load_sample_collection", verbosity=0)
    monkeypatch.setattr(demo, "SAMPLE_CARDS", demo.SAMPLE_CARDS[:1])

    call_command("load_sample_collection", verbosity=0)

    assert CollectionItem.objects.count() == 1


def test_command_changes_nothing_if_tcgdex_fails(db, two_card_sample, monkeypatch):
    monkeypatch.setattr(
        demo,
        "SAMPLE_CARDS",
        [("swsh3-136", "normal", "NM", 1), ("swsh3-138", "normal", "NM", 1)],
    )
    real_get = two_card_sample.get

    def failing(url, **kwargs):
        if url.endswith("swsh3-138"):
            raise requests.ConnectionError()
        return real_get(url, **kwargs)

    monkeypatch.setattr(requests, "get", failing)

    with pytest.raises(CommandError, match="Nothing was changed"):
        call_command("load_sample_collection", verbosity=0)

    assert not CollectionItem.objects.exists()
    assert not User.objects.exists()


def test_sample_list_is_distinct_cards_in_every_condition():
    keys = [(card, variant, condition) for card, variant, condition, _ in demo.SAMPLE_CARDS]

    assert len(keys) == len(set(keys)) == len({card for card, _, _ in keys}) == 26
    assert {condition for _, _, condition in keys} == set(CollectionItem.Condition.values)


# Limits


def press_demo(ip):
    """One new visitor at this address pressing the button."""
    client = Client()
    response = client.post(
        reverse("start_demo"), REMOTE_ADDR="10.0.0.1", headers={"x-real-ip": ip}
    )
    return client, response


def demo_accounts():
    return User.objects.filter(username__startswith="demo:")


def test_each_address_gets_five_demos_an_hour(sample):
    for _ in range(5):
        assert press_demo("203.0.113.5")[1].url == reverse("my_collection")

    client, response = press_demo("203.0.113.5")

    assert response.url == reverse("home")
    assert "_auth_user_id" not in client.session
    assert "several demos in the last hour" in client.get("/").content.decode()
    assert demo_accounts().count() == 5
    # The proxy's address is the same for everyone, so it mustn't be what counts.
    assert press_demo("198.51.100.7")[1].url == reverse("my_collection")


def test_hourly_limit_lifts_and_old_addresses_are_forgotten(sample):
    for _ in range(5):
        press_demo("203.0.113.5")
    DemoStart.objects.update(created_at=timezone.now() - timedelta(minutes=61))

    assert press_demo("203.0.113.5")[1].url == reverse("my_collection")
    assert DemoStart.objects.count() == 1


def test_deleting_accounts_does_not_reset_the_hourly_limit(sample):
    for _ in range(5):
        press_demo("203.0.113.5")
    demo_accounts().delete()

    assert press_demo("203.0.113.5")[1].url == reverse("home")


def test_the_oldest_demo_makes_way_past_the_cap(sample, monkeypatch):
    assert demo.MAX_DEMO_ACCOUNTS == 100
    monkeypatch.setattr(demo, "MAX_DEMO_ACCOUNTS", 3)
    regular = User.objects.create_user(username="ash")
    made = []
    for n in range(3):
        client, _ = press_demo(f"203.0.113.{n}")
        made.append(int(client.session["_auth_user_id"]))
    # Give them clearly different ages, the first being the oldest.
    for age, pk in zip((30, 20, 10), made):
        User.objects.filter(pk=pk).update(
            date_joined=timezone.now() - timedelta(minutes=age)
        )

    client, _ = press_demo("203.0.113.9")

    newest = int(client.session["_auth_user_id"])
    assert set(demo_accounts().values_list("pk", flat=True)) == {*made[1:], newest}
    assert User.objects.filter(pk__in=[regular.pk, sample.pk]).count() == 2
