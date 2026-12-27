"""The "Worth grading" notes on My Collection."""

import datetime
from decimal import Decimal

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

from cards.collection import save_graded_prices
from cards.models import GradedPrice, GradedPriceLookup

from .test_grading import borders, saved_check
from .test_pricetracker import tracker  # noqa: F401 (a fixture)
from .test_queries import add

URL = reverse("my_collection")


@pytest.fixture
def user(client, django_user_model):
    user = django_user_model.objects.create_user(username="ash")
    client.force_login(user)
    return user


def save_prices(item, prices, *, sales=10, days_ago=0, variant=None):
    """prices is {(company, grade): dollars}, saved as one lookup."""
    variant = variant or item.variant
    save_graded_prices(
        item.card,
        variant,
        [
            {"company": company, "grade": Decimal(grade), "price_usd": Decimal(price),
             "sales": sales}
            for (company, grade), price in prices.items()
        ],
    )
    then = timezone.localdate() - datetime.timedelta(days=days_ago)
    for model in (GradedPrice, GradedPriceLookup):
        model.objects.filter(card=item.card, variant=variant).update(date=then)


# With a raw price of $100 and centering that allows a PSA 10.
WORTH_IT = {("PSA", "10"): 600, ("PSA", "9"): 300}
ONLY_A_10 = {("PSA", "10"): 600, ("PSA", "9"): 105}


def checked(user, name="Pikachu", prices=WORTH_IT, **card):
    """An entry with a perfectly centred check and saved graded prices."""
    item = add(user, name, price="100.00", **card)
    saved_check(item, front=borders(), back=borders())
    if prices:
        save_prices(item, prices)
    return item


def notes(client, view):
    """What the notes on the page say."""
    page = client.get(URL, {"view": view}).content.decode()
    return [
        part.split("</span>")[0].strip()
        for part in page.split('class="grading-note">')[1:]
    ]


def test_worth_it(client, user):
    checked(user)

    assert notes(client, "list") == ["Worth grading at PSA"]
    assert notes(client, "binder") == ["Worth grading"]


def test_only_if_it_gets_a_10(client, user):
    checked(user, prices=ONLY_A_10)

    assert notes(client, "list") == ["Only worth it as a PSA 10"]
    assert notes(client, "binder") == ["Only as a PSA 10"]


def test_the_grade_is_the_one_the_centering_allows(client, user):
    item = add(user, "Pikachu", price="100.00")
    saved_check(item, front=borders(58), back=borders())  # a PSA 9 at most
    save_prices(item, {("PSA", "9"): 600, ("PSA", "8"): 105})

    assert notes(client, "list") == ["Only worth it as a PSA 9"]


def test_the_company_and_grade_are_the_real_ones(client, user):
    checked(user, prices={("Beckett", "9.5"): 600, ("Beckett", "9"): 105})

    assert notes(client, "list") == ["Only worth it as a Beckett 9.5"]
    assert notes(client, "binder") == ["Only as a Beckett 9.5"]


def test_it_goes_by_the_company_the_cards_page_lists_first(client, user):
    # PSA comes before TAG in name, but TAG's answer is the better one.
    checked(user, prices=ONLY_A_10 | {("TAG", "10"): 600, ("TAG", "9"): 300})

    assert notes(client, "list") == ["Worth grading at TAG"]


@pytest.mark.parametrize(
    "prices, sales, condition",
    [
        ({("PSA", "10"): 120, ("PSA", "9"): 100}, 10, "NM"),  # not worth it
        ({("PSA", "10"): 600, ("PSA", "9"): 200}, 10, "NM"),  # too close to call
        ({("PSA", "10"): 600}, 10, "NM"),  # can't say: no PSA 9 sales
        (WORTH_IT, 2, "NM"),  # can't say: too few sales
        (WORTH_IT, 10, "LP"),  # can't say: not Near Mint
    ],
)
def test_any_other_answer_shows_nothing(client, user, prices, sales, condition):
    item = checked(user, prices=None, condition=condition)
    save_prices(item, prices, sales=sales)

    assert notes(client, "list") == []
    assert notes(client, "binder") == []


@pytest.mark.parametrize(
    "prices, answer",
    [
        (WORTH_IT, "Worth it"),
        (ONLY_A_10, "Only if it gets a 10"),
        ({("PSA", "10"): 600, ("PSA", "9"): 200}, "Too close to call"),
    ],
)
def test_the_cards_page_says_the_same(client, user, prices, answer):
    item = checked(user, prices=prices)
    visit = item.centering_checks.get().visit

    response = client.post(reverse("graded_prices", args=[item.pk]), {"visit": visit})

    first = response.context["grading"]["companies"][0]["verdict"]
    assert (first.company, first.answer) == ("PSA", answer)
    assert bool(notes(client, "list")) == (answer != "Too close to call")


def test_a_newer_check_with_only_one_side_is_passed_over(client, user):
    item = checked(user)
    saved_check(item, front=borders(90))
    saved_check(item, back=borders(99))

    assert notes(client, "list") == ["Worth grading at PSA"]


def test_the_newest_check_with_both_sides_counts(client, user):
    item = checked(user)
    saved_check(item, front=borders(90), back=borders())  # below every grade

    assert notes(client, "list") == []


@pytest.mark.parametrize(
    "sides", [{}, {"front": borders()}, {"back": borders()}]
)
def test_no_note_without_a_check_with_both_sides(client, user, sides):
    item = add(user, "Pikachu", price="100.00")
    if sides:
        saved_check(item, **sides)
    save_prices(item, WORTH_IT)

    assert notes(client, "list") == []


def test_another_variants_prices_dont_count(client, user):
    item = checked(user, prices=None, variant="holo")
    save_prices(item, WORTH_IT, variant="normal")

    assert notes(client, "list") == []


@pytest.mark.parametrize("days_ago, shown", [(30, 1), (31, 0)])
def test_graded_prices_over_30_days_old_show_nothing(client, user, days_ago, shown):
    item = checked(user, prices=None)
    save_prices(item, WORTH_IT, days_ago=days_ago)

    assert len(notes(client, "list")) == shown
    assert len(notes(client, "binder")) == shown


def test_only_the_last_lookup_counts(client, user):
    item = checked(user, prices=None)
    save_prices(item, WORTH_IT, days_ago=10)
    # Looked up again today, and no sales were found.
    save_graded_prices(item.card, item.variant, [])

    assert notes(client, "list") == []


def test_opening_the_collection_looks_nothing_up(
    client, user, tracker, fake_tcgdex  # noqa: F811
):
    item = checked(user, prices=None)
    save_prices(item, WORTH_IT, days_ago=8)  # old enough for the card's page to
    checked(user, "Mew", prices=None)  # and one with none saved

    for view in ("list", "binder"):
        client.get(URL, {"view": view})

    assert tracker.calls == [] and fake_tcgdex.calls == []


def test_the_binder_note_replaces_the_set_and_marks_the_pocket(client, user):
    checked(user)
    add(user, "Potion", price="1.00")

    page = client.get(URL, {"view": "binder"}).content.decode()

    assert page.count('class="pocket worth"') == 1
    assert page.count('class="set-line"') == 1  # only the card with no note


def test_htmx_results_have_the_notes_too(client, user):
    checked(user)

    page = client.get(URL, {"view": "list"}, headers={"HX-Request": "true"})

    assert "Worth grading at PSA" in page.content.decode()


@pytest.mark.parametrize("view", ["list", "binder"])
def test_the_queries_dont_grow_with_the_entries(client, user, view):
    def count():
        with CaptureQueriesContext(connection) as captured:
            client.get(URL, {"view": view})
        return len(captured)

    checked(user, "Card 0")
    client.get(URL, {"view": view})  # the first visit also saves the session
    one = count()
    for n in range(1, 15):
        checked(user, f"Card {n}")

    assert count() == one
