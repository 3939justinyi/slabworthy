"""The self check: saving its answers and the highest grade they leave open."""

import datetime
import uuid

import pytest
from django.urls import reverse

from cards.grading import centering_ceilings, highest_ceilings
from cards.models import CenteringStandard, FlawRule

from .test_collection_notes import notes, save_prices
from .test_grading import borders, saved_check
from .test_pricetracker import tracker  # noqa: F401 (a fixture)
from .test_queries import add

pytestmark = pytest.mark.django_db

# Every grade saved, as a lookup does, for a card that sells for $100 raw.
PRICES = {
    ("PSA", "10"): 600, ("PSA", "9"): 300, ("PSA", "8"): 110, ("PSA", "7"): 90,
    ("Beckett", "9.5"): 400, ("Beckett", "9"): 200, ("Beckett", "8"): 100,
    ("Beckett", "7"): 80,
    ("TAG", "10"): 500, ("TAG", "9"): 250, ("TAG", "8.5"): 120, ("TAG", "8"): 100,
}


@pytest.fixture
def user(client, django_user_model):
    user = django_user_model.objects.create_user(username="ash")
    client.force_login(user)
    return user


@pytest.fixture
def item(user):
    return add(user, "Pikachu", price="100.00")


@pytest.fixture
def check(item):
    """A perfectly centred check, which allows the highest grade everywhere."""
    return saved_check(item, front=borders(), back=borders())


def highest(front=50, **answers):
    """{company: (grade or None, why)} for a card with these answers."""
    standards = list(CenteringStandard.objects.all())
    centered = centering_ceilings(borders(front), borders(), "Pokemon", standards)
    answers = dict.fromkeys(["corners", "edges", "surface"], "") | answers
    found = highest_ceilings(centered, answers, FlawRule.objects.all(), standards)
    return {
        c.company: (None if c.grade is None else float(c.grade), c.held_by)
        for c in found
    }


def grades(front=50, **answers):
    return [grade for grade, _ in highest(front, **answers).values()]


def tap(client, check, **fields):
    """What a tap sends, and the panel that comes back."""
    url = reverse("self_check", args=[check.item_id])
    response = client.post(url, {"visit": str(check.visit), **fields})
    return " ".join(response.content.decode().split())


def card_page(client, item):
    page = client.get(reverse("item", args=[item.pk])).content.decode()
    return " ".join(page.split())


def panel_grades(page):
    """["8", "below 7", ...] from the top of the answer panel."""
    found = page.split("<dl>")[1].split("</dl>")[0]
    return [
        part.split("</dd>")[0].replace("<small>", "").replace("</small>", "").strip()
        for part in found.split("<dd>")[1:]
    ]


def test_the_migration_fills_in_the_rules():
    rules = FlawRule.objects.all()

    assert rules.count() == 21
    rule = rules.get(company="PSA", area="edges", answer="small")
    assert rule.best_grade == 9
    assert rule.reason == (
        "Edges don't come up above a 6, so this is our reading. We count it as "
        "the one small flaw a 9 allows."
    )
    assert rule.answer_label == "A speck or two"
    assert rules.filter(best_grade=None).count() == 4
    assert {(r.company, r.source_url) for r in rules} == {
        ("PSA", "https://www.psacard.com/gradingstandards"),
        ("Beckett", "https://www.beckett.com/grading/scale"),
        ("TAG", "https://taggrading.com/pages/rubric"),
    }
    assert {r.date_checked for r in rules} == {datetime.date(2026, 12, 27)}
    for found in rules:
        found.full_clean()


# The lowest grade wins.


def test_nothing_answered_leaves_what_the_centering_allows():
    assert grades() == [10, 9.5, 10]
    assert grades(front=58) == [9, 8, 9]


def test_clean_answers_lower_nothing():
    assert grades(corners="none", edges="none", surface="none") == [10, 9.5, 10]


def test_a_flaw_lowers_each_company_by_its_own_rule():
    found = highest(corners="small")

    assert found["PSA"] == (
        8, "An 8 allows slight fraying on one or two corners. A 9 doesn't."
    )
    assert [grade for grade, _ in found.values()] == [8, 8, 9]


def test_the_centering_wins_when_it_is_lower_and_its_reason_is_kept():
    found = highest(front=58, surface="line")  # PSA's line rule allows a 10

    assert found["PSA"] == (9, "Front left to right is 58/42, and a 10 needs 55/45.")
    assert found["Beckett"][0] == 8


def test_the_lowest_of_several_flaws_wins():
    found = highest(corners="small", surface="scratch")

    assert found["Beckett"] == (
        8, "An 8 allows slight flaws you can see up close. A 9 allows only a "
        "speck you have to hunt for.",
    )


# PSA counts flaws.


def test_one_flaw_is_left_to_its_own_rule():
    assert grades(surface="line")[0] == 10


def test_two_flaws_hold_psa_to_an_8():
    found = highest(edges="small", surface="line")

    assert found["PSA"] == (8, "An 8 is as high as PSA goes with two flaws.")
    assert found["Beckett"][0] == 9 and found["TAG"][0] == 9


def test_three_flaws_hold_psa_to_a_7():
    found = highest(corners="small", edges="small", surface="line")

    assert found["PSA"] == (7, "A 7 is as high as PSA goes with three flaws.")
    assert [found["Beckett"][0], found["TAG"][0]] == [8, 9]


def test_a_flaws_own_reason_is_kept_when_the_count_gives_the_same_grade():
    found = highest(corners="small", edges="small")

    assert found["PSA"] == (
        8, "An 8 allows slight fraying on one or two corners. A 9 doesn't."
    )


# Below the lowest grade listed.


def test_a_dent_puts_a_card_below_every_lowest_grade():
    assert grades(surface="dent") == [None, None, None]


def test_a_card_below_the_lowest_grade_is_said_so(client, item, check, tracker):
    page = tap(client, check, surface="dent")

    assert panel_grades(page) == ["below 7", "below 7", "below 8"]
    assert "Below PSA 7. No grade from 5 up mentions a dent or a crease." in page
    assert "This card is below the lowest grade checked here." in page
    assert "<button type=\"submit\">Show graded prices" not in page
    assert tracker.calls == []


# Saving the answers.


def test_each_answer_is_saved_as_it_is_tapped(client, check):
    tap(client, check, corners="small")
    check.refresh_from_db()
    assert check.answers == {"corners": "small", "edges": "", "surface": ""}

    tap(client, check, edges="none")
    check.refresh_from_db()
    assert check.answers == {"corners": "small", "edges": "none", "surface": ""}


def test_the_panel_says_the_rest_is_assumed_clean_until_all_are_in(client, check):
    start = card_page(client, check.item)
    assert "Highest grade, if the rest is clean" in start
    assert "Answer the three questions to see what else holds it back." in start
    assert panel_grades(start) == ["10", "9.5", "10"]

    some = tap(client, check, corners="small", edges="none")
    assert "Highest grade, if the rest is clean" in some
    assert "PSA 8. An 8 allows slight fraying" in some

    done = tap(client, check, corners="small", edges="none", surface="none")
    assert "Highest grade now" in done
    assert panel_grades(done) == ["8", "8", "9"]


def test_a_clean_card_is_not_told_something_holds_it(client, check):
    page = tap(client, check, corners="none", edges="none", surface="none")

    assert "PSA 10. Nothing you picked holds it back." in page


def test_the_rulers_and_heading_stay_about_centering(client, check):
    tap(client, check, surface="dent")

    page = card_page(client, check.item)

    assert "<h2>Centering allows a PSA 10</h2>" in page
    assert "Beckett 9.5 and TAG 10 too." in page
    # Each company's numbers give the grade the panel does, and why.
    assert "PSA: below 7. No grade from 5 up mentions a dent or a crease." in page


def test_the_picked_answers_come_back_checked(client, check):
    tap(client, check, corners="worn")

    page = card_page(client, check.item)

    assert 'name="corners" value="worn" autocomplete="off" checked' in page
    assert page.count(" checked>") == 1


@pytest.mark.parametrize("answer", ["dent", "nonsense"])
def test_an_answer_that_isnt_offered_is_refused(client, check, answer):
    url = reverse("self_check", args=[check.item_id])

    response = client.post(url, {"visit": str(check.visit), "corners": answer})

    assert response.status_code == 400
    check.refresh_from_db()
    assert check.corners == ""


def test_the_questions_need_both_sides(client, item):
    check = saved_check(item, front=borders())
    url = reverse("self_check", args=[item.pk])

    assert "Your turn to look" not in card_page(client, item)
    response = client.post(url, {"visit": str(check.visit), "corners": "small"})
    assert response.status_code == 404


def test_the_check_page_has_the_questions_once_both_sides_are_in(client, check):
    url = reverse("centering", args=[check.item_id])
    assert "Your turn to look" not in client.get(url).content.decode()

    # The back arrives again, as when it's retaken.
    from .test_centering_page import card_photo, upload

    photo = card_photo((3.0, 3.0, 3.0, 3.0))
    page = upload(client, check.item, "back", photo, check.visit).content.decode()

    assert "Your turn to look" in page


def test_retaking_a_photo_keeps_the_answers(client, check):
    from .test_centering_page import card_photo, upload

    tap(client, check, corners="worn")

    photo = card_photo((3.0, 3.0, 3.0, 3.0))
    upload(client, check.item, "front", photo, check.visit)

    check.refresh_from_db()
    assert check.corners == "worn"


def test_nobody_answers_on_someone_elses_check(client, check, django_user_model):
    gary = django_user_model.objects.create_user(username="gary")
    client.force_login(gary)
    url = reverse("self_check", args=[check.item_id])
    mine = add(gary, "Eevee")

    theirs = client.post(url, {"visit": str(check.visit), "corners": "worn"})
    # Nor by naming their check under a card of one's own.
    borrowed = client.post(
        reverse("self_check", args=[mine.pk]),
        {"visit": str(check.visit), "corners": "worn"},
    )

    assert (theirs.status_code, borrowed.status_code) == (404, 404)
    check.refresh_from_db()
    assert check.corners == ""


def test_an_answer_takes_a_post_and_a_login(client, check):
    url = reverse("self_check", args=[check.item_id])

    assert client.get(url).status_code == 405
    client.logout()
    assert client.post(url, {"visit": str(uuid.uuid4())}).status_code == 302


# The grading answers follow, and never cost anything.


def test_the_verdict_follows_the_answer_without_a_lookup(client, item, check, tracker):
    save_prices(item, PRICES)
    assert "Worth grading at PSA" in card_page(client, item)

    page = tap(client, check, corners="worn")

    assert "PSA 7:" in page and "PSA 10:" not in page
    assert "Worth grading at PSA" not in page
    assert tracker.calls == []


@pytest.mark.parametrize("days_ago", [None, 8, 40])
def test_a_tap_never_looks_prices_up(client, item, check, tracker, days_ago):
    if days_ago is not None:
        save_prices(item, PRICES, days_ago=days_ago)

    for answer in ("small", "worn", "none"):
        tap(client, check, corners=answer)

    assert tracker.calls == []


def test_a_tap_keeps_the_orders_numbers(client, item, check, tracker):
    save_prices(item, PRICES)
    order = {"cards": "20", "shipping": "40", "selling_fee": "10"}

    page = tap(client, check, corners="small", **order)

    assert 'name="cards" value="20"' in page
    assert '<details class="fold" open>' in page


def test_a_tap_with_numbers_that_make_no_sense_uses_the_usual_ones(client, check):
    page = tap(client, check, corners="small", cards="0", shipping="x")

    check.refresh_from_db()
    assert check.corners == "small" and "Check the numbers" not in page


def test_the_notes_on_my_collection_follow_the_answers(client, item, check):
    save_prices(item, PRICES)
    assert notes(client, "list") == ["Worth grading at PSA"]

    tap(client, check, surface="dent")

    assert notes(client, "list") == []


def test_the_admin_lists_and_edits_the_rules(admin_client):
    listed = admin_client.get(reverse("admin:cards_flawrule_changelist"))
    rule = FlawRule.objects.get(company="TAG", area="surface", answer="dent")
    url = reverse("admin:cards_flawrule_change", args=[rule.pk])

    assert "Dent or crease" in listed.content.decode()
    assert admin_client.get(url).status_code == 200


def test_the_admin_refuses_an_answer_from_another_area(admin_client):
    response = admin_client.post(
        reverse("admin:cards_flawrule_add"),
        {
            "company": "PSA", "area": "corners", "answer": "dent",
            "reason": "x", "source_url": "https://example.com",
            "date_checked": "2026-12-27",
        },
    )

    assert "For corners, use one of: small, worn." in response.content.decode()
    assert FlawRule.objects.count() == 21
