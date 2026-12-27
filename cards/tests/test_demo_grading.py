"""The demo's grading answers: sample checks, saved prices and who may look up."""

import copy
import datetime
import re
from decimal import Decimal

import pytest
from django.contrib.auth.models import User
from django.core.management import call_command
from django.urls import reverse
from django.utils import timezone

from cards import demo
from cards.models import CenteringCheck, GradedPrice, GradedPriceLookup

from .conftest import FURRET
from .test_demo import start_demo
from .test_grading import borders, saved_check
from .test_pricetracker import grade, record, tracker  # noqa: F401 (a fixture)
from .test_queries import add

pytestmark = pytest.mark.django_db

# (TCGdex ID, name, TCGplayer ID, raw price, graded prices): as on 2026-12-24.
CARDS = [
    ("ex3-97", "Rayquaza ex", 88642, 690.56, {
        "psa10": grade(6250, 29), "psa9": grade(3025.50, 80),
        "bgs9_5": grade(2150, 10), "bgs9": grade(1225, 12),
    }),
    ("sv08-238", "Pikachu ex", 590027, 207.21, {
        "psa10": grade(649.50, 907), "psa9": grade(194.07, 736),
        "tag10": grade(551.25, 58), "tag9": grade(227, 26),
        "bgs9_5": grade(290, 53), "bgs9": grade(188.50, 20),
    }),
    ("swsh7-95", "Umbreon VMAX", 246720, 26.13, {
        "psa9": grade(40.98, 236), "psa8": grade(27.99, 24),
        "tag9": grade(55, 6), "tag8_5": grade(33, 1),
    }),
]


@pytest.fixture
def three_cards(tracker, fake_tcgdex, monkeypatch):
    """A sample of just the three cards with sample checks, faked at both APIs."""
    for tcgdex_id, name, product, raw, by_grade in CARDS:
        card = copy.deepcopy(FURRET) | {
            "id": tcgdex_id,
            "name": name,
            "variants": {"holo": True},
            "pricing": {
                "tcgplayer": {
                    "holofoil": {"productId": product, "marketPrice": raw}
                }
            },
        }
        fake_tcgdex.responses[f"cards/{tcgdex_id}"] = card
        tracker.records[product] = record("Holofoil", by_grade)
    monkeypatch.setattr(
        demo, "SAMPLE_CARDS", [(card[0], "holo", "NM", 1) for card in CARDS]
    )
    return tracker


def load():
    call_command("load_sample_collection", verbosity=0)


def checks(user):
    found = CenteringCheck.objects.filter(item__user=user)
    return found.order_by("item__card__tcgdex_id")


def sample_owner():
    return User.objects.get(username=demo.SAMPLE_USERNAME)


def tap(client, check):
    url = reverse("graded_prices", args=[check.item_id])
    response = client.post(url, {"visit": str(check.visit)})
    return " ".join(response.content.decode().split())


def card_page(client, check):
    url = reverse("item", args=[check.item_id])
    return " ".join(client.get(url).content.decode().split())


def headline(page):
    """The answer the newest check's panel leads with."""
    return page.split('class="verdict">')[1].split("</p>")[0]


def age_the_lookups(days):
    then = timezone.localdate() - datetime.timedelta(days=days)
    GradedPriceLookup.objects.update(date=then)
    GradedPrice.objects.update(date=then)


def test_the_sample_checks_are_for_near_mint_sample_cards():
    listed = {(card, variant): condition for card, variant, condition, _ in demo.SAMPLE_CARDS}

    assert len(demo.SAMPLE_CHECKS) == 3
    assert [listed[key] for key in demo.SAMPLE_CHECKS] == ["NM"] * 3


# Loading the sample.


def test_loading_gives_three_cards_a_check_with_both_sides(three_cards):
    load()
    load()

    found = checks(sample_owner())
    assert [c.item.card.name for c in found] == ["Rayquaza ex", "Pikachu ex", "Umbreon VMAX"]
    assert all(c.is_sample for c in found)
    assert all(c.front_left_right and c.back_top_bottom for c in found)


def test_a_check_no_longer_listed_is_removed(three_cards, monkeypatch):
    load()
    monkeypatch.setattr(demo, "SAMPLE_CHECKS", {})

    load()

    assert not CenteringCheck.objects.exists()


def test_loading_looks_the_three_up_once_a_week(three_cards):
    load()
    load()
    assert sorted(three_cards.calls) == [88642, 246720, 590027]

    age_the_lookups(7)
    load()
    assert len(three_cards.calls) == 6


def test_without_a_key_the_sample_still_loads(three_cards, settings, capsys):
    settings.PRICE_TRACKER_API_KEY = ""

    call_command("load_sample_collection")

    assert "aren't set up" in capsys.readouterr().out
    assert checks(sample_owner()).count() == 3
    assert three_cards.calls == []


def test_running_out_of_credits_stops_the_lookups(three_cards, capsys):
    three_cards.status = 429

    call_command("load_sample_collection")

    assert "Run this again tomorrow" in capsys.readouterr().out
    assert len(three_cards.calls) == 1
    assert checks(sample_owner()).count() == 3


def test_one_failed_lookup_doesnt_stop_the_others(three_cards, capsys):
    three_cards.status = 500

    call_command("load_sample_collection")

    assert capsys.readouterr().out.count("Couldn't get graded prices") == 3
    assert len(three_cards.calls) == 3


# The demo.


def test_each_demo_gets_its_own_copy_of_the_checks(client, three_cards):
    load()

    visitor = start_demo(client)

    copies, originals = checks(visitor), checks(sample_owner())
    assert [c.item.card.name for c in copies] == [c.item.card.name for c in originals]
    assert all(c.is_sample and c.item.user == visitor for c in copies)
    assert [c.front_left for c in copies] == [c.front_left for c in originals]

    copies.first().item.delete()
    assert checks(sample_owner()).count() == 3


def test_the_three_cards_show_three_different_answers_without_a_tap(
    client, three_cards
):
    load()
    visitor = start_demo(client)
    three_cards.calls.clear()

    said = {
        check.item.card.name: headline(card_page(client, check))
        for check in checks(visitor)
    }

    assert said == {
        "Rayquaza ex": "Worth grading at PSA",
        "Pikachu ex": "Only worth it as a PSA 10",
        "Umbreon VMAX": "Not worth grading at PSA or TAG",  # no Beckett sales
    }
    assert three_cards.calls == []


def test_the_demos_collection_marks_two_of_the_three(client, three_cards):
    load()
    start_demo(client)

    response = client.get(reverse("my_collection"), {"view": "list"})

    marked = {
        item.card.name: (item.grading_note.company, item.grading_note.only_as)
        for item in response.context["items"]
        if item.grading_note
    }
    assert marked == {"Rayquaza ex": ("PSA", ""), "Pikachu ex": ("PSA", "10")}


def test_a_demo_sees_old_saved_prices_and_never_looks_up(
    client, three_cards, fake_tcgdex, settings
):
    load()
    age_the_lookups(40)
    visitor = start_demo(client)
    three_cards.calls.clear()
    fake_tcgdex.calls.clear()
    settings.PRICE_TRACKER_API_KEY = ""  # saved prices need none

    check = checks(visitor).first()
    page = card_page(client, check)

    then = timezone.localdate() - datetime.timedelta(days=40)
    assert f"Graded prices from {then:%b} {then.day}, {then.year}" in page
    assert "$6,250.00" in page
    assert "Show graded prices" not in page and "Get new prices" not in page
    assert three_cards.calls == [] and fake_tcgdex.calls == []


def test_a_demo_with_nothing_saved_says_it_cant_look_up(client, three_cards):
    three_cards.status = 500
    load()
    three_cards.calls.clear()
    visitor = start_demo(client)

    page = tap(client, checks(visitor).first())

    assert "The demo doesn&#x27;t look up graded prices" in page
    assert three_cards.calls == []


def test_sample_numbers_keep_their_tag(client, three_cards):
    load()
    visitor = start_demo(client)
    check = checks(visitor).first()
    tag = 'class="sample-tag">Sample</span>'

    page = card_page(client, check)
    assert page.count(tag) == 1

    saved_check(check.item, front=borders(), back=borders())
    page = card_page(client, check)

    # Only the folded sample check has it, not the real one now shown in full.
    newest, older = page.split('<details class="fold older', 1)
    assert tag not in newest
    assert tag in older.split("</summary>")[0]


def test_the_demos_collection_links_to_the_three_cards(client, three_cards):
    load()
    visitor = start_demo(client)

    page = client.get(reverse("my_collection")).content.decode()

    words = " ".join(re.sub(r"<[^>]+>", "", page).split())
    assert (
        "Is grading worth it? Open Pikachu ex, Rayquaza ex or Umbreon VMAX, answer "
        "the three questions and watch the answer change (sample numbers)." in words
    )
    assert "Show graded prices" not in page
    for check in checks(visitor):
        assert f'href="{reverse("item", args=[check.item_id])}#checks"' in page
        assert 'id="checks"' in client.get(
            reverse("item", args=[check.item_id])
        ).content.decode()


def test_other_collections_have_no_such_line(client, django_user_model):
    user = django_user_model.objects.create_user(username="ash")
    client.force_login(user)
    add(user, "Pikachu", price=Decimal(1))

    page = client.get(reverse("my_collection")).content.decode()

    assert "Is grading worth it?" not in page
