"""A check whose card has had its real grade saved: its page, and what's refused."""

import uuid
from decimal import Decimal

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils.html import strip_tags

from cards import photo_check
from cards.collection import save_real_grade
from cards.models import CenteringCheck

from .test_centering_page import card_photo, upload
from .test_collection_notes import WORTH_IT, save_prices
from .test_grading import borders, saved_check
from .test_pricetracker import tracker  # noqa: F401 (a fixture)
from .test_queries import add

pytestmark = pytest.mark.django_db

ADD_GRADE = "Back from grading? Add its grade"


@pytest.fixture
def user(client, django_user_model):
    user = django_user_model.objects.create_user(username="ash")
    client.force_login(user)
    return user


@pytest.fixture
def item(user):
    return add(user, "Pikachu", price="100.00")


def checked(item, grade="9", **answers):
    """A perfectly centred check, with a PSA grade unless grade is None."""
    check = saved_check(item, front=borders(), back=borders())
    CenteringCheck.objects.filter(pk=check.pk).update(**answers)
    check.refresh_from_db()
    if grade:
        save_real_grade(check, "PSA", Decimal(grade))
    return check


def card_page(client, item):
    page = client.get(reverse("item", args=[item.pk])).content.decode()
    return " ".join(page.split())


def came_back(check):
    return reverse("came_back", args=[check.item_id, check.visit])


def test_each_check_with_both_sides_has_the_row(client, item):
    older = checked(item, None)
    newer = checked(item, None)
    saved_check(item, front=borders())  # one side

    page = card_page(client, item)

    assert page.count(ADD_GRADE) == 2
    for check in (older, newer):
        assert f'<a class="go" href="{came_back(check)}?next=' in page


def test_the_check_page_has_no_row(client, item):
    response = upload_both(client, item, uuid.uuid4())

    assert "Each company" in response and ADD_GRADE not in response


def upload_both(client, item, visit):
    """Both sides of an evenly bordered card, and the page's last part."""
    photo = card_photo((3.0, 3.0, 3.0, 3.0))
    upload(client, item, "front", photo, visit)
    return upload(client, item, "back", photo, visit).content.decode()


def test_a_graded_check_shows_what_was_seen_and_what_it_got(client, item):
    check = checked(item, corners="none", edges="small")

    page = card_page(client, item)

    assert "<h2>Centering allows a PSA 10</h2>" in page
    assert page.count('class="ruler"') == 4
    assert "<h2>What you saw</h2> <p>Kept as it was when you saved the grade.</p>" in page
    for row in (
        "<dt>Corners</dt><dd>All sharp</dd>",
        "<dt>Edges</dt><dd>A speck or two</dd>",
        "<dt>Surface</dt><dd>Not answered</dd>",
    ):
        assert row in page
    panel = page.split('<div class="answer got">')[1].split("</div>")[0]
    assert '<p class="verdict">PSA 9</p>' in panel
    assert "That&#x27;s the highest grade the app gave it." in panel  # 9: its edges
    assert f'href="{came_back(check)}?next=' in panel
    for gone in (ADD_GRADE, 'class="asks"', "Is grading worth it?",
                 "Each company", "Cards, shipping", "Show graded prices"):
        assert gone not in page


def test_removing_the_grade_brings_the_rest_back(client, item):
    check = checked(item)

    client.post(reverse("remove_grade", args=[item.pk, check.visit]))
    page = card_page(client, item)

    assert ADD_GRADE in page and 'class="asks"' in page
    assert "What it really got" not in page


def test_an_older_graded_check_is_folded_to_its_grade(client, item):
    checked(item, "8.5")
    checked(item, None)

    page = card_page(client, item)

    line = page.split('<span class="line">')[1].split("</summary>")[0]
    assert strip_tags(line).strip().endswith(", Graded PSA 8.5")
    assert page.count(ADD_GRADE) == 1


def test_removing_the_card_says_what_goes_with_it(client, user, item):
    assert "go with it" not in card_page(client, item)
    checked(item)

    assert "Its checks and real grades go with it." in card_page(client, item)
    client.post(reverse("remove_item", args=[item.pk]))
    assert not CenteringCheck.objects.exists()


# New answers and new photos are refused until the grade is removed.


@pytest.mark.parametrize(
    "name, data",
    [
        ("self_check", {"corners": "worn"}),
        ("graded_prices", {}),
        ("graded_prices", {"cards": "3", "shipping": "30", "selling_fee": "13"}),
    ],
    ids=["a new answer", "show prices", "recalculate"],
)
def test_a_tap_from_a_page_opened_earlier_is_refused(
    client, item, tracker, name, data  # noqa: F811
):
    check = checked(item, corners="none")

    response = client.post(
        reverse(name, args=[item.pk]), {"visit": str(check.visit), **data}
    )

    page = response.content.decode()
    assert response.status_code == 200
    assert "its answers are kept as they were" in page and "PSA 9" in page
    assert "Is grading worth it?" not in page
    check.refresh_from_db()
    assert check.corners == "none" and tracker.calls == []


@pytest.mark.parametrize("sample", [False, True])
def test_a_new_photo_is_refused_without_being_read(
    client, item, monkeypatch, sample
):
    check = checked(item)
    before = CenteringCheck.objects.values().get()

    def read(*args):
        raise AssertionError("The photo was measured")

    monkeypatch.setattr(photo_check, "check", read)

    if sample:  # the demo's button, which sends no file
        url = reverse("centering_side", args=[item.pk, "front"])
        response = client.post(url, {"visit": str(check.visit), "sample": "1"})
    else:
        photo = card_photo((4.0, 2.0, 3.0, 3.0))
        response = upload(client, item, "front", photo, check.visit)

    page = response.content.decode()
    assert response.status_code == 200
    assert "This check has a real grade, so its photos are kept." in page
    assert "photo again above" not in page and "What it really got" in page
    assert "HX-Trigger" not in response
    assert CenteringCheck.objects.values().get() == before


def test_a_new_check_of_the_same_card_is_still_taken(client, item):
    checked(item)

    page = upload_both(client, item, uuid.uuid4())

    assert "Each company" in page
    assert CenteringCheck.objects.count() == 2


def test_the_label_can_still_be_changed(client, item):
    check = checked(item)

    client.post(
        reverse("centering_label", args=[item.pk]),
        {"visit": str(check.visit), "label": "blue sleeve"},
    )

    check.refresh_from_db()
    assert check.label == "blue sleeve"


# The notes.


def worth_grading(item):
    """An entry that would be noted "Worth grading": a check and saved prices."""
    check = checked(item, None)
    save_prices(item, WORTH_IT)
    return check


def collection(client, view):
    page = client.get(reverse("my_collection"), {"view": view}).content.decode()
    return " ".join(page.split())


@pytest.mark.parametrize("view", ["list", "binder"])
def test_the_collection_says_graded_instead_of_worth_grading(client, item, view):
    check = worth_grading(item)
    assert "Worth grading" in collection(client, view)

    save_real_grade(check, "PSA", Decimal(9))
    page = collection(client, view)

    assert '<span class="graded-note">Graded PSA 9</span>' in page
    assert "Worth grading" not in page and "pocket worth" not in page


def test_below_the_lowest_grade_reads_that_way(client, item):
    save_real_grade(checked(item, None), "TAG", None)

    assert "Graded below TAG 8</span>" in collection(client, "binder")


def test_the_cards_page_says_graded_and_that_the_price_is_raw(client, item):
    check = worth_grading(item)
    page = card_page(client, item)
    assert "Worth grading at PSA" in page and "raw, as of" not in page

    save_real_grade(check, "PSA", Decimal(9))
    page = card_page(client, item)

    assert '<a class="graded" href="#answer">Graded PSA 9</a>' in page
    assert "<p>raw, as of Dec 7, 2026</p>" in page
    assert "Worth grading" not in page and page.count('id="answer"') == 1


def test_only_the_newest_full_check_makes_the_note(client, item):
    save_prices(item, WORTH_IT)
    checked(item)  # graded
    checked(item, None)  # a newer check, not graded

    page = card_page(client, item)

    assert "Worth grading at PSA" in page and "raw, as of" not in page
    assert "Graded PSA 9</a>" not in page
    assert "graded-note" not in collection(client, "list")

    checked(item)  # newest of all, and graded
    saved_check(item, front=borders())  # one side doesn't count
    assert "Graded PSA 9</a>" in card_page(client, item)


def test_the_query_count_is_the_same_however_many_are_graded(client, user):
    def add_two(name):
        worth_grading(add(user, f"{name} worth", price="100.00"))
        checked(add(user, f"{name} graded", price="100.00"))

    def queries_for(view):
        with CaptureQueriesContext(connection) as captured:
            client.get(reverse("my_collection"), {"view": view})
        return len(captured)

    add_two("Abra")
    client.get(reverse("my_collection"), {"view": "list"})  # sets the session up
    few = [queries_for("list"), queries_for("binder")]
    for number in range(6):
        add_two(f"Card {number}")

    assert [queries_for("list"), queries_for("binder")] == few
