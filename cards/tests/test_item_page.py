"""Each card's own page: its details, past centering checks and their labels."""

import datetime
import uuid

import pytest
from django.urls import reverse
from django.utils import timezone

from cards.models import CenteringCheck

from .test_centering_page import blank, card_photo, upload
from .test_queries import add


@pytest.fixture
def user(client, django_user_model):
    user = django_user_model.objects.create_user(username="ash")
    client.force_login(user)
    return user


@pytest.fixture
def item(user):
    return add(user, "Pikachu", price="12.00", quantity=3)


@pytest.fixture(scope="module")
def front():
    return card_photo((4.0, 2.0, 3.0, 3.0))


def page_of(client, item):
    return client.get(reverse("item", args=[item.pk])).content.decode()


def saved_check(item, days_ago=0, **fields):
    check = CenteringCheck.objects.create(item=item, visit=uuid.uuid4(), **fields)
    when = timezone.now() - datetime.timedelta(days=days_ago)
    CenteringCheck.objects.filter(pk=check.pk).update(checked_at=when)
    return check


def set_label(client, item, visit, label):
    url = reverse("centering_label", args=[item.pk])
    return client.post(url, {"visit": str(visit), "label": label})


def test_a_tile_opens_the_card_and_holds_nothing_to_press(client, item):
    page = client.get(reverse("my_collection"), {"search": "pika"}).content.decode()

    link = f'href="{reverse("item", args=[item.pk])}?next=%2Fcollection%2F%3Fsearch%3Dpika"'
    assert link in page
    assert "×3" in page
    assert "$12.00 each" in page
    start = page.index('class="pocket-card"')
    tile = page[start : page.index("</a>", start)]
    for thing in ("<button", "<a ", "<input", "Check centering", "Edit", "Remove"):
        assert thing not in tile


def test_card_page_has_the_details_and_every_action(client, item):
    item.notes = "From a friend"
    item.save()

    page = page_of(client, item)

    for text in ("Pikachu", "Set 1, normal", "Near Mint, 3 copies", "From a friend"):
        assert text in page
    assert "$12.00 <small>each</small>" in page and "as of Dec 7, 2026" in page
    assert "Check this card" in page and "Past checks" in page
    # The checks come before editing and removing.
    assert page.index('id="checks"') < page.index("Edit quantity") < page.index("Remove from")
    assert reverse("centering", args=[item.pk]) in page
    assert reverse("remove_item", args=[item.pk]) in page
    assert "Save changes" in page
    assert "None yet." in page


def test_card_page_is_never_cached(client, item):
    # Otherwise swiping back after a check could show the list without it.
    response = client.get(reverse("item", args=[item.pk]))

    assert "no-store" in response["Cache-Control"]


def test_past_checks_are_listed_newest_first(client, item):
    widths = {"front_left": 4.0, "front_right": 2.0, "front_top": 3, "front_bottom": 3}
    saved_check(item, days_ago=1, label="middle one", **widths)
    saved_check(item, days_ago=9, label="old one", **widths)
    saved_check(item, days_ago=0, label="new one", **widths)

    page = page_of(client, item)

    places = [page.index(f'value="{name} one"') for name in ("new", "middle", "old")]
    assert places == sorted(places)
    assert "66.7/33.3" in page
    # None of them has a back.
    assert "check again with both the front and back photos" in page
    assert page.count("front only</span>") == 2  # the two folded ones


def test_another_entrys_checks_are_not_listed(client, user, item):
    other = add(user, "Eevee")
    saved_check(other, label="eevee copy")

    assert "eevee copy" not in page_of(client, item)


def test_a_label_typed_before_any_photo_is_saved_after_the_first(
    client, item, front
):
    visit = uuid.uuid4()

    early = set_label(client, item, visit, "blue sleeve")

    assert "first measured photo" in early.content.decode()
    assert not CenteringCheck.objects.exists()

    # A saved photo tells the page, and the label field then posts again.
    response = upload(client, item, "front", front, visit)
    assert response["HX-Trigger"] == "check-saved"
    later = set_label(client, item, visit, "blue sleeve")

    assert later.content.decode() == "<span>Label saved.</span>"
    assert CenteringCheck.objects.get().label == "blue sleeve"


def test_a_refused_photo_announces_nothing(client, item):
    response = upload(client, item, "front", blank(), uuid.uuid4())

    assert "HX-Trigger" not in response


def test_the_check_page_has_a_label_field_wired_up(client, item):
    page = client.get(reverse("centering", args=[item.pk])).content.decode()

    assert reverse("centering_label", args=[item.pk]) in page
    assert "check-saved from:body" in page
    assert 'maxlength="40"' in page


def test_a_label_can_be_changed_and_removed_later(client, item):
    check = saved_check(item, front_left=3, front_right=3, front_top=3, front_bottom=3)

    set_label(client, item, check.visit, "  first copy  ")
    check.refresh_from_db()
    assert check.label == "first copy"
    assert 'value="first copy"' in page_of(client, item)

    response = set_label(client, item, check.visit, "")
    check.refresh_from_db()
    assert check.label == ""
    assert response.content.decode() == "<span>Label removed.</span>"


def test_retaking_a_photo_keeps_the_label(client, item, front):
    visit = uuid.uuid4()
    upload(client, item, "front", front, visit)
    set_label(client, item, visit, "second copy")

    upload(client, item, "front", front, visit)

    assert CenteringCheck.objects.get().label == "second copy"


def test_a_label_is_short(client, item):
    check = saved_check(item)

    response = set_label(client, item, check.visit, "x" * 41)

    assert "40 characters or fewer" in response.content.decode()
    check.refresh_from_db()
    assert check.label == ""


def test_a_label_is_shown_as_text(client, item):
    saved_check(item, label='"><script>x</script>')

    assert "<script>x" not in page_of(client, item)


def test_nobody_else_can_see_or_label_a_check(client, item, django_user_model):
    gary = django_user_model.objects.create_user(username="gary")
    theirs = add(gary, "Eevee")
    check = saved_check(theirs, label="gary's")

    # Their item, and their check's ID through my own item.
    assert client.get(reverse("item", args=[theirs.pk])).status_code == 404
    assert set_label(client, theirs, check.visit, "mine now").status_code == 404
    set_label(client, item, check.visit, "mine now")

    check.refresh_from_db()
    assert check.label == "gary's"


def test_label_requests_that_make_no_sense(client, item):
    url = reverse("centering_label", args=[item.pk])

    assert client.get(url).status_code == 405
    assert set_label(client, item, "not-a-uuid", "x").status_code == 400
