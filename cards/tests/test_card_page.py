"""The top of a card's page: its note, and which check is left open for it."""

import datetime
import uuid

import pytest
from django.urls import reverse
from django.utils import timezone

from cards.models import CenteringCheck

from .test_collection_notes import ONLY_A_10, save_prices
from .test_grading import borders, saved_check
from .test_queries import add

pytestmark = pytest.mark.django_db

WORTH_IT = {("PSA", "10"): 600, ("PSA", "9"): 300, ("PSA", "8"): 105, ("PSA", "7"): 90}


@pytest.fixture
def user(client, django_user_model):
    user = django_user_model.objects.create_user(username="ash")
    client.force_login(user)
    return user


@pytest.fixture
def item(user):
    return add(user, "Pikachu", price="100.00")


def full_check(item, days_ago=0):
    check = saved_check(item, front=borders(), back=borders())
    return aged(check, days_ago)


def aged(check, days_ago):
    when = timezone.now() - datetime.timedelta(days=days_ago)
    CenteringCheck.objects.filter(pk=check.pk).update(checked_at=when)
    return check


def card_page(client, item):
    page = client.get(reverse("item", args=[item.pk])).content.decode()
    return " ".join(page.split())


def note(page):
    """What the note at the top says, without its link."""
    inside = page.split('id="card-note"')[1].split("</p>")[0].split(">", 1)[1]
    return inside.replace('<a href="#answer">', "").replace("</a>", "").strip()


@pytest.mark.parametrize(
    "prices, words",
    [(WORTH_IT, "Worth grading at PSA"), (ONLY_A_10, "Only worth it as a PSA 10")],
)
def test_the_note_is_my_collections_and_jumps_to_the_answer(client, item, prices, words):
    full_check(item)
    save_prices(item, prices)

    page = card_page(client, item)

    assert note(page) == words
    assert '<a href="#answer">' in page
    assert page.count('id="answer"') == 1


def test_no_note_with_nothing_to_say(client, item):
    full_check(item)

    assert note(card_page(client, item)) == ""


def test_the_answer_is_on_the_newest_full_check(client, item):
    full_check(item, days_ago=5)
    newer = full_check(item)

    page = card_page(client, item)

    before_older = page.split('<details class="fold older')[0]
    assert 'id="answer"' in before_older
    assert f'value="{newer.visit}"' in before_older
    assert '<details class="fold older first-older">' in page  # and it's closed


def test_a_one_sided_newest_check_leaves_the_newest_full_one_open(client, item):
    oldest = full_check(item, days_ago=9)
    full = full_check(item, days_ago=5)
    saved_check(item, front=borders())  # front only, and newest
    save_prices(item, WORTH_IT)

    page = card_page(client, item)

    folds = page.split('<details class="fold older')[1:]
    assert folds[0].startswith(' first-older" open>')
    assert 'id="answer"' in folds[0] and f'value="{full.visit}"' in folds[0]
    assert folds[1].startswith('">') and f'value="{oldest.visit}"' in folds[1]
    assert note(page) == "Worth grading at PSA"


def tap(client, check, *, on, **fields):
    """A tap on the self check, from the page at this address."""
    url = reverse("self_check", args=[check.item_id])
    response = client.post(
        url,
        {"visit": str(check.visit), **fields},
        headers={"HX-Current-URL": f"http://testserver{on}"},
    )
    return " ".join(response.content.decode().split())


def test_a_tap_brings_the_note_up_to_date(client, item):
    check = full_check(item)
    save_prices(item, WORTH_IT)
    on = reverse("item", args=[item.pk]) + "?next=%2Fcollection%2F"

    still = tap(client, check, on=on, corners="none")
    gone = tap(client, check, on=on, surface="dent")

    assert 'id="card-note" hx-swap-oob="true"' in still
    assert note(still) == "Worth grading at PSA"
    assert note(gone) == ""


def test_the_check_page_is_sent_no_note(client, item):
    check = full_check(item)
    on = reverse("centering", args=[item.pk])

    assert "card-note" not in tap(client, check, on=on, corners="none")


def test_recalculating_keeps_the_note(client, item):
    check = full_check(item)
    save_prices(item, WORTH_IT)

    response = client.post(
        reverse("graded_prices", args=[item.pk]),
        {"visit": str(check.visit), "cards": "1", "shipping": "30", "selling_fee": "13.25"},
        headers={"HX-Current-URL": f"http://testserver/collection/{item.pk}/"},
    )

    assert note(" ".join(response.content.decode().split())) == "Worth grading at PSA"


def test_a_visit_nobody_made_shows_nothing(client, item):
    full_check(item)
    url = reverse("self_check", args=[item.pk])

    response = client.post(url, {"visit": str(uuid.uuid4()), "corners": "none"})

    assert response.status_code == 404


# Can't say, for lack of sales.


def test_no_sales_names_the_company_and_the_break_even_price(client, user):
    item = add(user, "Weedle", price="0.20")
    full_check(item)
    save_prices(item, {("PSA", "9"): 5})

    page = card_page(client, item)

    assert (
        "No sales were found for a PSA 10. One would have to sell for $80.88 to "
        "break even, and this card sells for $0.20 raw." in page
    )
