"""The block that shows a check's result: the rulers and the answer."""

import datetime
from decimal import Decimal

import pytest
from django.urls import reverse
from django.utils import timezone
from django.utils.html import strip_tags

from cards import result, worth
from cards.models import CenteringStandard
from cards.worth import Graded, Verdict

from .test_collection_notes import ONLY_A_10, WORTH_IT, notes, save_prices
from .test_grading import borders, saved_check
from .test_pricetracker import furret_item, tracker  # noqa: F401 (a fixture)
from .test_queries import add

pytestmark = pytest.mark.django_db


def rulers(front=None, back=None, supertype="Pokemon"):
    """{title: Ruler} for a card with these two sides."""
    sides = {"front": front, "back": back}
    standards = list(CenteringStandard.objects.all())
    found = result.rulers(sides, supertype, standards)
    return {ruler.title: ruler for ruler in found}


def ends(ruler):
    """[(label, the ratio its block ends at)], worked back from the widths."""
    end = 75 if ruler.title.startswith("Front") else 100
    reached, found = 50, []
    for block in ruler.blocks:
        reached += block.width * (end - 50) / 100
        found.append((block.label, round(reached, 1)))
    return found


# The rulers.


def test_each_block_ends_at_its_grades_limit():
    found = rulers(borders(), borders())

    assert ends(found["Front, left to right"]) == [
        ("10", 55), ("9", 60), ("8", 65), ("7", 70),
    ]
    assert ends(found["Back, left to right"]) == [("10", 75), ("9, 8 or 7", 90)]
    assert found["Front, left to right"].rest == 20  # 70 to 75
    assert found["Back, top to bottom"].rest == 20  # 90 to 100
    assert [b.shade for b in found["Front, top to bottom"].blocks] == [10, 9, 8, 7]
    assert [b.shade for b in found["Back, top to bottom"].blocks] == [10, 8]


def test_the_blocks_follow_the_limits_in_the_admin():
    CenteringStandard.objects.filter(company="PSA", grade=8).update(front_limit=60)
    CenteringStandard.objects.filter(company="PSA", grade=7).update(front_limit=80)

    ruler = rulers(borders())["Front, left to right"]

    # 9 and 8 now share a block, and 7's stops where the ruler does.
    assert ends(ruler) == [("10", 55), ("9 or 8", 60), ("7", 75)]
    assert ruler.rest == 0


@pytest.mark.parametrize(
    "front, back, on_front, on_back",
    [
        (50, 50, 0, 0),
        (57.3, 61, 29.2, 22),
        (75, 100, 100, 100),
        (52.04, 52.06, 8, 4.2),  # to one decimal, as shown
    ],
)
def test_the_line_lands_at_the_ratio(front, back, on_front, on_back):
    found = rulers(borders(front), borders(back))

    assert found["Front, left to right"].mark == pytest.approx(on_front)
    assert found["Back, left to right"].mark == pytest.approx(on_back)


def test_a_ratio_past_the_end_puts_the_line_at_the_end():
    ruler = rulers(borders(82))["Front, left to right"]

    assert (ruler.mark, ruler.ratio) == (100, "82.0/18.0")


def test_the_ratio_names_left_and_top_first():
    found = rulers(borders(47.8, 61.4))

    assert found["Front, left to right"].ratio == "47.8/52.2"
    assert found["Front, top to bottom"].ratio == "61.4/38.6"
    # The line goes by the wider border, whichever side that is.
    assert found["Front, left to right"].mark == pytest.approx(8.8)


@pytest.mark.parametrize("supertype", ["Trainer", "Energy"])
def test_a_thin_topped_front_has_no_blocks_top_to_bottom(supertype):
    found = rulers(borders(50, 58), borders(), supertype=supertype)

    skipped = found.pop("Front, top to bottom")
    assert (skipped.judged, skipped.blocks, skipped.ratio) == (False, (), "58.0/42.0")
    assert all(ruler.judged and ruler.blocks for ruler in found.values())


# The pages.


@pytest.fixture
def user(client, django_user_model):
    user = django_user_model.objects.create_user(username="ash")
    client.force_login(user)
    return user


@pytest.fixture
def item(user):
    return add(user, "Pikachu", price="100.00")


def card_page(client, item):
    response = client.get(reverse("item", args=[item.pk]))
    return " ".join(response.content.decode().replace("&#x27;", "'").split())


def test_a_card_page_leads_with_what_psa_allows(client, item):
    saved_check(item, front=borders(57.3), back=borders(61))

    page = card_page(client, item)

    assert "<h2>Centering allows a PSA 9</h2>" in page
    assert (
        '<p class="held">Front left to right is 57.3/42.7, and a 10 needs 55/45.</p>'
        in page
    )
    assert "Beckett allows an 8 and TAG a 9. The tall line is your card" in page
    assert page.count('class="ruler"') == 4
    assert page.count('class="mark" style="left: 29.2%"') == 1


def test_a_card_held_back_nowhere_says_too(client, item):
    saved_check(item, front=borders(), back=borders())

    page = card_page(client, item)

    assert "<h2>Centering allows a PSA 10</h2>" in page
    assert "Beckett 9.5 and TAG 10 too." in page
    assert 'class="held"' not in page


def test_a_card_under_every_grade_says_so_without_a_tap(client, item):
    saved_check(item, front=borders(90), back=borders(99))

    page = card_page(client, item)

    assert "<h2>Centering is below a PSA 7</h2>" in page
    assert "Beckett allows less than a 7 and TAG less than an 8." in page
    assert 'class="verdict">Can\'t say</p>' in page
    assert "below the lowest grade checked here" in page
    assert "Show graded prices" not in page and "Graded prices from" not in page


def test_a_trainers_page_says_that_ruler_isnt_judged(client, user):
    trainer = add(user, "Nest Ball", supertype="Trainer")
    saved_check(trainer, front=borders(50, 58), back=borders())

    page = card_page(client, trainer)

    assert "Not judged on Trainer cards" in page
    assert page.count('class="mark"') == 3


@pytest.mark.parametrize("side, other", [("front", "back"), ("back", "front")])
def test_a_check_with_one_side_shows_its_two_rulers(client, item, side, other):
    saved_check(item, **{side: borders()})

    page = card_page(client, item)

    assert page.count('class="ruler"') == 2
    assert f"{side.capitalize()}, left to right" in page
    assert f"{other.capitalize()}, left to right" not in page
    assert "check again with both the front and back photos" in page
    assert 'class="answer"' not in page and "Centering allows" not in page


def test_older_checks_are_folded_to_a_line(client, item):
    older = saved_check(item, front=borders(63), back=borders())
    older.label = "blue sleeve"
    older.save()
    saved_check(item, front=borders(90), back=borders())
    saved_check(item, front=borders(), back=borders())
    today = timezone.localdate()
    date = f"{today:%b} {today.day}, {today.year}"

    page = card_page(client, item)

    lines = [
        strip_tags(part.split("</summary>")[0]).strip()
        for part in page.split('<span class="line">')[1:]
    ]
    assert lines == [f"{date}, below PSA 7", f"{date}, blue sleeve, PSA 8"]
    assert page.index("Centering allows a PSA 10") < page.index('<span class="line">')


def test_an_older_line_gives_the_grade_after_the_self_check(client, item):
    older = saved_check(item, front=borders(), back=borders())
    older.corners, older.edges, older.surface = "small", "none", "none"
    older.save()
    saved_check(item, front=borders(), back=borders())

    page = card_page(client, item)

    line = page.split('<span class="line">')[1].split("</summary>")[0]
    assert strip_tags(line).strip().endswith(", PSA 8")  # its centering allows a 10


def test_a_tap_on_an_older_check_changes_its_line(client, item):
    older = saved_check(item, front=borders(), back=borders())
    newest = saved_check(item, front=borders(), back=borders())

    def tap(check):
        return client.post(
            reverse("self_check", args=[item.pk]),
            {"visit": str(check.visit), "corners": "small"},
            headers={"HX-Current-URL": f"http://testserver/collection/{item.pk}/"},
        ).content.decode()

    assert (
        f'id="line-grade-{older.visit}" hx-swap-oob="true">PSA 8</span>' in tap(older)
    )
    assert "line-grade" not in tap(newest)  # shown in full, with no line


# Each answer's sentence.


def verdict(answer, *gains, why=""):
    grades = tuple(
        Graded(Decimal(grade), Decimal(500), 10, None if gain is None else Decimal(gain))
        for grade, gain in zip(("10", "9"), gains)
    )
    return Verdict("PSA", answer, why, grades)


@pytest.mark.parametrize(
    "verdict, headline, sentence",
    [
        (
            verdict(worth.WORTH_IT, "1285.59", "36.39"),
            "Worth grading at PSA",
            "A PSA 10 gains $1,285.59 next to selling it raw, and a PSA 9 gains "
            "$36.39.",
        ),
        (
            verdict("Only if it gets a 10", "212.40", "-31.75"),
            "Only worth it as a PSA 10",
            "A PSA 10 gains $212.40 next to selling it raw, but a PSA 9 loses "
            "$31.75.",
        ),
        (
            verdict(worth.TOO_CLOSE, "400", "-4.10"),
            "Too close to call",
            "A PSA 10 gains $400.00 next to selling it raw, but a PSA 9 is close "
            "to breaking even: it loses $4.10.",
        ),
        (
            verdict(worth.NOT_WORTH_IT, "-24.10", "-40"),
            "Not worth grading",
            "Even a PSA 10 loses $24.10 next to selling it raw.",
        ),
        (
            verdict(worth.CANT_SAY, why="There's no raw price for this card."),
            "Can't say",
            "There's no raw price for this card.",
        ),
    ],
    ids=["worth-it", "only-if", "too-close", "not-worth-it", "cant-say"],
)
def test_each_answers_words(verdict, headline, sentence):
    assert result.headline([verdict]) == headline
    assert result.reason([verdict]) == sentence


# Short of every company losing, the ones that do are named.


def of(company, answer):
    """A company's Verdict: one that loses, or one with nothing to go on."""
    if answer == worth.CANT_SAY:
        return Verdict(company, answer, "There's no raw price for this card.")
    return Verdict(
        company, answer, "",
        (Graded(Decimal(10), Decimal(500), 10, Decimal("-24.10")),),
    )


@pytest.mark.parametrize(
    "answers, headline, end",
    [
        (
            [("PSA", worth.NOT_WORTH_IT), ("Beckett", worth.CANT_SAY),
             ("TAG", worth.CANT_SAY)],
            "Not worth grading at PSA",
            "raw. Can't say for Beckett or TAG.",
        ),
        (
            [("PSA", worth.NOT_WORTH_IT), ("Beckett", worth.NOT_WORTH_IT),
             ("TAG", worth.CANT_SAY)],
            "Not worth grading at PSA or Beckett",
            "raw. Can't say for TAG.",
        ),
        (
            # Named in the pages' order, whichever loses least.
            [("TAG", worth.NOT_WORTH_IT), ("PSA", worth.NOT_WORTH_IT),
             ("Beckett", worth.CANT_SAY)],
            "Not worth grading at PSA or TAG",
            "raw. Can't say for Beckett.",
        ),
        (
            [("PSA", worth.NOT_WORTH_IT), ("Beckett", worth.NOT_WORTH_IT),
             ("TAG", worth.NOT_WORTH_IT)],
            "Not worth grading",
            "next to selling it raw.",
        ),
    ],
    ids=["psa", "psa-or-beckett", "psa-or-tag", "all-three"],
)
def test_not_worth_it_names_who_loses(answers, headline, end):
    verdicts = [of(company, answer) for company, answer in answers]

    assert result.headline(verdicts) == headline
    assert result.reason(verdicts).endswith(end)


def test_the_page_names_who_loses(client, item):
    saved_check(item, front=borders(), back=borders())
    save_prices(item, {("PSA", "10"): 120, ("PSA", "9"): 100})  # none for the others

    page = card_page(client, item)

    assert (
        '<p class="verdict">Not worth grading at PSA</p> <p>Even a PSA 10 loses '
        "$52.64 next to selling it raw. Can't say for Beckett or TAG.</p>"
    ) in page


@pytest.mark.parametrize(
    "prices, headline, sentence",
    [
        # Raw $100, a $59.99 level for a $600 card and $30 shipping:
        # (600 - 100) x 0.8675 - 59.99 - 30.
        (
            WORTH_IT,
            "Worth grading at PSA",
            "A PSA 10 gains $343.76 next to selling it raw, and a PSA 9 gains "
            "$83.51.",
        ),
        (
            ONLY_A_10,
            "Only worth it as a PSA 10",
            "A PSA 10 gains $343.76 next to selling it raw, but a PSA 9 loses "
            "$85.65.",
        ),
        (
            {
                ("PSA", "10"): 120, ("PSA", "9"): 100,
                ("Beckett", "9.5"): 100, ("Beckett", "9"): 100,
                ("TAG", "10"): 100, ("TAG", "9"): 100,
            },
            "Not worth grading",
            "Even a PSA 10 loses $52.64 next to selling it raw.",
        ),
        (
            {("PSA", "10"): 600},
            "Can't say",
            "No sales were found for a PSA 9. One would have to sell for $180.68 "
            "to break even, and this card sells for $100.00 raw.",
        ),
    ],
)
def test_the_page_shows_the_answer_and_why(client, item, prices, headline, sentence):
    saved_check(item, front=borders(), back=borders())
    save_prices(item, prices)

    page = card_page(client, item)

    assert f'<p class="verdict">{headline}</p> <p>{sentence}</p>' in page


@pytest.mark.parametrize("prices", [WORTH_IT, ONLY_A_10])
def test_the_panel_uses_my_collections_words(client, item, prices):
    saved_check(item, front=borders(), back=borders())
    save_prices(item, prices)

    note = notes(client, "list")

    assert f'<p class="verdict">{note[0]}</p>' in card_page(client, item)


# How old the prices are, and what may spend credits.


def with_prices(item, days_ago):
    check = saved_check(item, front=borders(), back=borders())
    save_prices(item, WORTH_IT, days_ago=days_ago)
    return check


def date_shown(days_ago):
    date = timezone.localdate() - datetime.timedelta(days=days_ago)
    return f"Graded prices from {date:%b} {date.day}, {date.year}"


def test_fresh_prices_show_with_no_button(client, item, tracker):  # noqa: F811
    with_prices(item, days_ago=6)

    page = card_page(client, item)

    assert "Worth grading at PSA" in page and date_shown(6) in page
    assert "Get new prices" not in page and "Show graded prices" not in page
    assert tracker.calls == []


def test_prices_8_days_old_show_with_a_button_for_new_ones(
    client, item, tracker  # noqa: F811
):
    with_prices(item, days_ago=8)

    page = card_page(client, item)

    assert "Worth grading at PSA" in page and date_shown(8) in page
    assert ">Get new prices</button>" in page
    assert "Show graded prices" not in page
    assert tracker.calls == []
    assert notes(client, "list") == ["Worth grading at PSA"]


def test_prices_31_days_old_need_the_first_button(client, item, tracker):  # noqa: F811
    with_prices(item, days_ago=31)

    page = card_page(client, item)

    assert ">Show graded prices</button>" in page
    assert 'class="verdict"' not in page and "Graded prices from" not in page
    assert "Get new prices" not in page
    assert tracker.calls == []
    assert notes(client, "list") == []


def test_without_a_key_saved_prices_still_show_with_no_button(client, item):
    with_prices(item, days_ago=8)

    page = card_page(client, item)

    assert "Worth grading at PSA" in page
    assert "Get new prices" not in page


def send(client, item, check, **data):
    url = reverse("graded_prices", args=[item.pk])
    response = client.post(url, {"visit": str(check.visit)} | data)
    assert response.status_code == 200
    return " ".join(response.content.decode().replace("&#x27;", "'").split())


ORDER = {"cards": 10, "shipping": 50, "selling_fee": "13.25"}


def test_get_new_prices_looks_up(client, user, tracker):  # noqa: F811
    item = furret_item(user)  # a card the fake APIs know
    check = with_prices(item, days_ago=8)

    page = send(client, item, check)

    assert tracker.calls == [219333]
    assert date_shown(0) in page


def test_recalculating_uses_the_prices_already_shown(client, item, tracker):  # noqa: F811
    check = with_prices(item, days_ago=8)

    page = send(client, item, check, **ORDER)

    assert tracker.calls == []
    assert date_shown(8) in page
    # (600 - 100) x 0.8675 - 59.99 - 5.
    assert "A PSA 10 gains $368.76" in page
    assert '<details class="fold" open> <summary>Cards, shipping' in page


def test_a_failed_new_lookup_keeps_what_was_shown(client, user, tracker):  # noqa: F811
    item = furret_item(user)
    check = with_prices(item, days_ago=8)
    tracker.status = 429

    page = send(client, item, check)

    assert "Try again tomorrow." in page
    assert "Worth grading at PSA" in page and date_shown(8) in page
    assert ">Get new prices</button>" in page


def test_a_demo_sees_prices_of_any_age_and_no_button(
    client, django_user_model, tracker  # noqa: F811
):
    demo = django_user_model.objects.create_user(username="demo:abc")
    client.force_login(demo)
    item = add(demo, "Pikachu", price="100.00")
    with_prices(item, days_ago=31)

    page = card_page(client, item)

    assert "Worth grading at PSA" in page and date_shown(31) in page
    assert "Get new prices" not in page and "Show graded prices" not in page
    assert tracker.calls == []
