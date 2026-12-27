"""The demo's four made-up grades."""

import copy

import pytest
from django.contrib.auth.models import User
from django.core.management import call_command
from django.urls import reverse

from cards import demo
from cards.collection import remove_real_grade, save_real_grade
from cards.models import CenteringCheck, RealGrade

from .conftest import FURRET
from .test_demo import start_demo
from .test_pricetracker import tracker  # noqa: F401 (a fixture)

pytestmark = pytest.mark.django_db

# (TCGdex ID, variant, name), in the order they're listed, newest first.
CARDS = [
    ("base3-4", "holo", "Dragonite"),
    ("swsh12.5-160", "holo", "Pikachu"),
    ("sv03.5-006", "holo", "Charizard ex"),
    ("bw1-1", "reverse", "Snivy"),
]

# What the design says each one shows: the app's highest, what it got, and how
# the two compare.
EXPECTED = [
    ("Dragonite", "TAG 10", "TAG 10", "same"),
    ("Pikachu", "Beckett 9", "Beckett 9", "same"),
    ("Charizard ex", "PSA 10", "PSA 9", "lower"),
    ("Snivy", "PSA 8", "PSA 9", "higher"),
]


@pytest.fixture
def four_cards(tracker, fake_tcgdex, monkeypatch):  # noqa: F811
    """A sample of just the four cards with made-up grades."""
    for tcgdex_id, variant, name in CARDS:
        fake_tcgdex.responses[f"cards/{tcgdex_id}"] = copy.deepcopy(FURRET) | {
            "id": tcgdex_id,
            "name": name,
            "variants": {variant: True},
        }
    monkeypatch.setattr(
        demo, "SAMPLE_CARDS", [(card[0], card[1], "NM", 1) for card in CARDS]
    )
    return tracker


def load():
    call_command("load_sample_collection", verbosity=0)


def sample_owner():
    return User.objects.get(username=demo.SAMPLE_USERNAME)


def results(user):
    """What Graded cards lists for someone, newest first."""
    found = RealGrade.objects.filter(centering_check__item__user=user)
    return [
        (r.centering_check.item.card.name, r.app_said, r.answer, r.outcome)
        for r in found.select_related("centering_check__item__card")
    ]


def demo_user():
    return User.objects.get(username__startswith=demo.DEMO_PREFIX)


def graded_page(client):
    return " ".join(client.get(reverse("graded_cards")).content.decode().split())


def test_loading_gives_the_four_grades_the_design_lists(four_cards):
    load()

    assert results(sample_owner()) == EXPECTED
    for check in CenteringCheck.objects.all():
        assert check.is_sample
        assert check.answers == {"corners": "none", "edges": "none", "surface": "none"}


def test_their_graded_prices_are_never_looked_up(four_cards):
    load()
    call_command("update_prices", verbosity=0)

    assert four_cards.calls == []


def test_every_one_is_a_card_in_the_sample():
    sample = {(card[0], card[1]) for card in demo.SAMPLE_CARDS}
    assert set(demo.SAMPLE_GRADES) <= sample
    assert not set(demo.SAMPLE_GRADES) & set(demo.SAMPLE_CHECKS)


def test_loading_twice_leaves_them_as_they_were(four_cards):
    load()
    before = list(RealGrade.objects.values())

    load()

    assert list(RealGrade.objects.values()) == before
    assert CenteringCheck.objects.count() == 4


def test_the_daily_job_brings_an_older_sample_up_to_date(four_cards):
    load()
    owner = sample_owner()
    # As on Railway before this: the cards, and none of the new checks.
    CenteringCheck.objects.all().delete()

    call_command("update_prices", verbosity=0)

    assert results(owner) == EXPECTED


def test_the_daily_job_puts_back_a_removed_grade(four_cards):
    load()
    remove_real_grade(CenteringCheck.objects.get(item__card__name="Snivy"))

    call_command("update_prices", verbosity=0)

    assert sorted(results(sample_owner())) == sorted(EXPECTED)


def test_the_daily_job_keeps_an_old_result(four_cards):
    load()
    check = CenteringCheck.objects.get(item__card__name="Snivy")
    RealGrade.objects.filter(centering_check=check).update(app_highest=10)

    call_command("update_prices", verbosity=0)

    assert RealGrade.objects.get(centering_check=check).app_highest == 10


def test_each_demo_gets_its_own_copy_in_the_same_order(client, four_cards):
    load()
    start_demo(client)
    visitor = demo_user()

    assert results(visitor) == EXPECTED
    checks = CenteringCheck.objects.filter(item__user=visitor)
    remove_real_grade(checks.get(item__card__name="Snivy"))
    save_real_grade(checks.get(item__card__name="Pikachu"), "PSA", None)
    assert results(sample_owner()) == EXPECTED


def test_the_demos_graded_cards_page_matches_the_design(client, four_cards):
    load()
    start_demo(client)

    page = graded_page(client)

    assert "Sample results are made up." in page
    assert '<th scope="col">Sample results</th>' in page
    assert "<strong>3 of 4</strong>graded no higher than the app allowed" in page
    assert "<strong>2 of 4</strong>got exactly the highest grade it gave" in page
    assert "centering only" not in page


def test_the_cards_page_says_the_grade_is_made_up(client, four_cards):
    load()
    start_demo(client)
    check = CenteringCheck.objects.get(item__user=demo_user(), item__card__name="Snivy")

    page = client.get(reverse("item", args=[check.item_id])).content.decode()

    assert "Sample: this grade is made up." in page
    assert '<span class="sample-tag">Sample</span>' in page


def test_things_to_try_opens_graded_cards_and_keeps_them_out(client, four_cards):
    load()
    start_demo(client)

    page = client.get(reverse("my_collection")).content.decode()

    tries = page.split("Things to try")[1].split("</article>")[0]
    assert f'href="{reverse("graded_cards")}">See how often' in tries
    assert "Is grading worth it?" not in tries
    for name in ("Dragonite", "Snivy"):
        assert name not in tries


def test_they_stay_out_of_the_line_after_a_grade_is_removed(client, four_cards):
    load()
    start_demo(client)
    checks = CenteringCheck.objects.filter(item__user=demo_user())
    remove_real_grade(checks.get(item__card__name="Snivy"))

    page = client.get(reverse("my_collection")).content.decode()

    assert "Is grading worth it?" not in page
    assert four_cards.calls == []
