"""The highest grade centering allows: the limits, the fees and the pages."""

import datetime
import uuid
from decimal import Decimal

import pytest
from django.urls import reverse

from cards.centering import Centering
from cards.grading import centering_ceilings
from cards.models import CenteringCheck, CenteringStandard, GradingFee

from .test_centering_page import blank, card_photo, upload
from .test_queries import add

pytestmark = pytest.mark.django_db


def borders(left_right=50.0, top_bottom=50.0):
    """A Centering with these bigger shares, from borders adding up to 10 mm."""
    return Centering(
        left=left_right / 10,
        right=(100 - left_right) / 10,
        top=top_bottom / 10,
        bottom=(100 - top_bottom) / 10,
    )


def ceilings(front=None, back=None, supertype="Pokemon"):
    """{company: what's said about it} for a card with these two sides."""
    found = centering_ceilings(
        front or borders(),
        back or borders(),
        supertype,
        list(CenteringStandard.objects.all()),
    )
    return {ceiling.company: str(ceiling) for ceiling in found}


def test_the_migration_fills_in_the_limits():
    limits = {
        (s.company, float(s.grade)): (float(s.front_limit), float(s.back_limit))
        for s in CenteringStandard.objects.all()
    }

    assert limits == {
        ("PSA", 10): (55, 75),
        ("PSA", 9): (60, 90),
        ("PSA", 8): (65, 90),
        ("PSA", 7): (70, 90),
        ("Beckett", 9.5): (55, 60),
        ("Beckett", 9): (55, 70),
        ("Beckett", 8): (60, 80),
        ("Beckett", 7): (65, 90),
        ("TAG", 10): (55, 65),
        ("TAG", 9): (60, 75),
        ("TAG", 8.5): (62.5, 85),
        ("TAG", 8): (65, 95),
    }
    one_way = CenteringStandard.objects.exclude(front_one_way_limit=None)
    assert [(str(s), s.front_one_way_limit) for s in one_way] == [("Beckett 9.5", 50)]
    assert set(CenteringStandard.objects.values_list("date_checked", flat=True)) == {
        datetime.date(2026, 12, 27)  # rechecked, by 0015
    }


def test_the_migration_fills_in_the_fees():
    assert GradingFee.objects.filter(company="PSA").count() == 7
    assert GradingFee.objects.filter(company="Beckett").count() == 4
    assert GradingFee.objects.filter(company="TAG").count() == 6
    bulk = GradingFee.objects.get(company="PSA", service_level__startswith="Bulk")
    assert (bulk.fee, bulk.max_card_value, bulk.minimum_cards, bulk.turnaround) == (
        Decimal("31.99"), 500, 15, "90 to 110",
    )
    assert not GradingFee.objects.filter(
        company="Beckett", max_card_value__isnull=False
    ).exists()
    still_open = GradingFee.objects.filter(company="Beckett", is_open=True)
    assert [fee.service_level for fee in still_open] == ["Express"]


def test_a_centred_card_gets_the_highest_grade_listed():
    assert ceilings() == {
        "PSA": "PSA 10. Centering allows the highest grade checked here.",
        "Beckett": "Beckett 9.5. Centering allows the highest grade checked here.",
        "TAG": "TAG 10. Centering allows the highest grade checked here.",
    }


def test_the_ratio_that_holds_a_grade_back_is_named():
    assert ceilings(front=borders(57))["PSA"] == (
        "PSA 9. Front left to right is 57/43, and a 10 needs 55/45."
    )


@pytest.mark.parametrize(
    "ratio, expected",
    [
        (55.0, "PSA 10."),
        (55.04, "PSA 10."),  # shown as 55/45
        (55.1, "PSA 9."),
    ],
)
def test_a_ratio_right_at_a_limit_passes(ratio, expected):
    assert ceilings(front=borders(ratio))["PSA"].startswith(expected)


def test_a_limit_with_a_decimal_is_met_exactly():
    assert ceilings(front=borders(62.5))["TAG"].startswith("TAG 8.5.")
    assert ceilings(front=borders(62.6))["TAG"] == (
        "TAG 8. Front left to right is 62.6/37.4, and an 8.5 needs 62.5/37.5."
    )


def test_the_back_counts_too():
    said = ceilings(back=borders(top_bottom=76))

    assert said["PSA"] == "PSA 9. Back top to bottom is 76/24, and a 10 needs 75/25."


def test_the_limit_missed_by_the_most_is_the_one_named():
    said = ceilings(front=borders(57), back=borders(80))

    assert said["PSA"] == "PSA 9. Back left to right is 80/20, and a 10 needs 75/25."


def test_a_card_under_the_lowest_grade_says_what_that_one_needs():
    assert ceilings(front=borders(75))["PSA"] == (
        "PSA: below 7. Front left to right is 75/25, and a 7 needs 70/30."
    )


@pytest.mark.parametrize(
    "left_right, top_bottom, grade",
    [
        (52, 55, "9.5"),  # 52/48 counts as 50/50
        (55, 52, "9.5"),
        (52.1, 55, "9"),
        (55.1, 50, "8"),
    ],
)
def test_becketts_front_rule_for_nine_and_a_half(left_right, top_bottom, grade):
    said = ceilings(front=borders(left_right, top_bottom))

    assert said["Beckett"].startswith(f"Beckett {grade}.")


def test_becketts_one_way_miss_shows_both_front_ratios():
    assert ceilings(front=borders(54, 53))["Beckett"] == (
        "Beckett 9. Front is 54/46 left to right and 53/47 top to bottom, "
        "and a 9.5 needs one of them at 50/50."
    )


@pytest.mark.parametrize("supertype", ["Trainer", "Energy"])
def test_a_thin_topped_front_is_not_judged_top_to_bottom(supertype):
    front = borders(54, 58)  # a well cut card: about 42/58 top to bottom

    said = ceilings(front=front, supertype=supertype)

    assert all("highest grade checked here" in line for line in said.values())
    assert ceilings(front=front)["PSA"].startswith("PSA 9.")


def test_a_trainers_back_is_still_judged_both_ways():
    said = ceilings(back=borders(top_bottom=76), supertype="Trainer")

    assert said["PSA"].startswith("PSA 9. Back top to bottom")


# The pages.


@pytest.fixture
def user(client, django_user_model):
    user = django_user_model.objects.create_user(username="ash")
    client.force_login(user)
    return user


@pytest.fixture
def item(user):
    return add(user, "Pikachu")


@pytest.fixture(scope="module")
def off_centre():
    return card_photo((4.0, 2.0, 3.0, 3.0))  # 66.7 / 33.3 left to right


@pytest.fixture(scope="module")
def centred():
    return card_photo((3.0, 3.0, 3.0, 3.0))


def saved_check(item, **sides):
    """A check holding these sides, each as a Centering."""
    fields = {
        f"{side}_{name}": getattr(found, name)
        for side, found in sides.items()
        for name in ("left", "right", "top", "bottom")
    }
    return CenteringCheck.objects.create(item=item, visit=uuid.uuid4(), **fields)


def item_page(client, item):
    return client.get(reverse("item", args=[item.pk])).content.decode()


def check_page(client, item):
    return client.get(reverse("centering", args=[item.pk])).content.decode()


def checked_page(client, item):
    """What the check page holds once both photos are in: the last response."""
    visit = uuid.uuid4()
    photo = card_photo((3.0, 3.0, 3.0, 3.0))
    upload(client, item, "front", photo, visit)
    return upload(client, item, "back", photo, visit).content.decode()


def test_the_check_page_shows_grades_once_both_sides_are_in(
    client, item, off_centre, centred
):
    visit = uuid.uuid4()
    assert "Add both photos" in check_page(client, item)

    first = upload(client, item, "front", off_centre, visit).content.decode()
    second = upload(client, item, "back", centred, visit).content.decode()

    assert 'id="result" aria-live="polite" hx-swap-oob="true"' in first
    assert "Add the back photo too" in first
    assert "Centering allows" not in first
    assert "<h2>Centering allows a PSA 7</h2>" in second
    assert "PSA 7. Front left to right is" in second


def test_a_back_on_its_own_asks_for_the_front(client, item, centred):
    page = upload(client, item, "back", centred, uuid.uuid4()).content.decode()

    assert "Add the front photo too" in page
    assert "Centering allows" not in page


def test_a_refused_retake_keeps_the_grades(client, item, centred):
    visit = uuid.uuid4()
    upload(client, item, "front", centred, visit)
    upload(client, item, "back", centred, visit)

    page = upload(client, item, "back", blank(), visit).content.decode()

    assert "PSA 10." in page


def test_history_shows_each_checks_grades(client, item):
    saved_check(item, front=borders(57), back=borders())

    page = item_page(client, item)

    assert "PSA 9. Front left to right is 57/43, and a 10 needs 55/45." in page
    assert "predicted" not in page.lower()


def test_history_asks_for_both_sides_when_one_is_missing(client, item):
    saved_check(item, front=borders())

    page = item_page(client, item)

    assert "check again with both the front and back photos" in page
    assert "Highest grade" not in page


@pytest.mark.parametrize("page_of", [item_page, checked_page])
def test_pages_say_what_the_grades_leave_out(client, item, page_of):
    saved_check(item, front=borders(), back=borders())

    page = page_of(client, item)

    assert "by the centering and by what you" in page
    assert "TAG&#x27;s Pristine 10" in page or "TAG's Pristine 10" in page
    assert "thinner top border" not in page


@pytest.mark.parametrize("page_of", [item_page, checked_page])
def test_a_trainer_cards_pages_say_why_top_to_bottom_is_skipped(client, user, page_of):
    trainer = add(user, "Nest Ball", supertype="Trainer")
    saved_check(trainer, front=borders(50, 58), back=borders())

    page = page_of(client, trainer)

    assert "thinner top border" in page
    if page_of is item_page:
        assert "PSA 10." in page


def test_limits_changed_in_the_admin_change_the_grade(client, item):
    CenteringStandard.objects.filter(company="PSA", grade=10).update(front_limit=60)
    saved_check(item, front=borders(57), back=borders())

    assert "PSA 10." in item_page(client, item)


@pytest.mark.parametrize("model", ["centeringstandard", "gradingfee"])
def test_the_admin_lists_and_edits_them(admin_client, model):
    listed = admin_client.get(reverse(f"admin:cards_{model}_changelist"))
    first = {"centeringstandard": CenteringStandard, "gradingfee": GradingFee}[
        model
    ].objects.first()
    edit = admin_client.get(reverse(f"admin:cards_{model}_change", args=[first.pk]))

    assert listed.status_code == 200
    assert edit.status_code == 200
