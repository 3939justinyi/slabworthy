"""A check whose card has had its real grade saved: its page, and what's refused."""

import uuid
from decimal import Decimal

import pytest
from django.urls import reverse
from django.utils.html import strip_tags

from cards import photo_check
from cards.collection import save_real_grade
from cards.models import CenteringCheck

from .test_centering_page import card_photo, upload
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
