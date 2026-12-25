"""The rules for whether grading is worth it: every answer, and the sums."""

from decimal import Decimal
from types import SimpleNamespace

import pytest

from cards import worth
from cards.models import GradingFee


def level(fee="20", *, company="PSA", max_value=None, minimum=1, open=True,
          members=False, name="Value"):
    return SimpleNamespace(
        company=company,
        service_level=name,
        fee=Decimal(fee),
        max_card_value=None if max_value is None else Decimal(max_value),
        minimum_cards=minimum,
        is_open=open,
        members_only=members,
    )


def graded(grade, price, sales=10):
    return worth.Graded(
        Decimal(grade), None if price is None else Decimal(price), sales
    )


# A $20 fee, no shipping and no selling fee: the gain is price - 100 - 20.
FREE = worth.Order(shipping=Decimal(0), selling_fee=Decimal(0))


def judge(*grades, raw="100", near_mint=True, fees=None, order=FREE):
    return worth.judge(
        "PSA",
        grades,
        raw_price=None if raw is None else Decimal(raw),
        near_mint=near_mint,
        fees=[level()] if fees is None else fees,
        order=order,
    )


def test_the_order_starts_as_one_card_30_dollars_shipping_and_eBays_fee():
    order = worth.Order()

    assert (order.cards, order.shipping, order.selling_fee) == (1, 30, Decimal("13.25"))


def test_the_gain_takes_off_the_selling_fee_the_grading_fee_and_shipping():
    order = worth.Order(cards=4, shipping=Decimal(30), selling_fee=Decimal("10"))

    # (300 - 100) x 0.9 - 20 - 7.50
    made = worth.gain(Decimal(300), Decimal(100), Decimal(20), order)

    assert made == Decimal("152.50")


# The five answers.


def test_losing_money_at_the_allowed_grade_is_not_worth_it():
    verdict = judge(graded("10", "119"), graded("9", "90"))

    assert verdict.answer == "Not worth it"
    assert [row.gain for row in verdict.grades] == [-1, -30]


def test_not_worth_it_is_checked_before_too_few_sales():
    verdict = judge(graded("10", "110", sales=1), graded("9", None))

    assert verdict.answer == "Not worth it"


@pytest.mark.parametrize(
    "grades, why",
    [
        ([graded("10", None), graded("9", "300")], "No sales were found for a 10."),
        ([graded("9", "300"), graded("8", None)], "No sales were found for an 8."),
        ([graded("10", "500", sales=2), graded("9", "300")], "fewer than 3 sales"),
        ([graded("10", "500"), graded("9", "300", sales=2)], "fewer than 3 sales"),
        ([graded("7", "500")], "no lower grade"),
        ([], "below the lowest grade"),
    ],
)
def test_a_missing_or_thin_price_means_cant_say(grades, why):
    verdict = judge(*grades)

    assert verdict.answer == "Can't say"
    assert why in verdict.why


def test_three_sales_are_enough():
    verdict = judge(graded("10", "500", sales=3), graded("9", "300", sales=3))

    assert verdict.answer == "Worth it"


# With a price of 133 at the lower grade, the gain is 13, under 13.30.
@pytest.mark.parametrize("lower", ["133", "120", "110"])
def test_within_a_tenth_of_the_lower_price_is_too_close_to_call(lower):
    assert judge(graded("10", "500"), graded("9", lower)).answer == "Too close to call"


def test_exactly_a_tenth_is_still_too_close():
    fees = [level("10")]
    # Gains and loses exactly a tenth: 200 - 170 - 10, and 100 - 100 - 10.
    gains = judge(graded("10", "500"), graded("9", "200"), raw="170", fees=fees)
    loses = judge(graded("10", "500"), graded("9", "100"), fees=fees)

    assert [gains.answer, loses.answer] == ["Too close to call"] * 2


def test_making_money_at_the_lower_grade_is_worth_it():
    verdict = judge(graded("10", "500"), graded("9", "200"))

    assert verdict.answer == "Worth it"
    assert [row.gain for row in verdict.grades] == [380, 80]


@pytest.mark.parametrize(
    "allowed, lower, answer",
    [("10", "9", "Only if it gets a 10"), ("8.5", "8", "Only if it gets an 8.5")],
)
def test_losing_at_the_lower_grade_means_only_the_allowed_one(allowed, lower, answer):
    assert judge(graded(allowed, "500"), graded(lower, "50")).answer == answer


# Before any of that.


@pytest.mark.parametrize(
    "kwargs, why",
    [({"raw": None}, "no raw price"), ({"near_mint": False}, "isn't marked Near Mint")],
)
def test_without_a_near_mint_raw_price_it_cant_say(kwargs, why):
    # A card that would otherwise be "Not worth it".
    verdict = judge(graded("10", "1"), graded("9", "1"), **kwargs)

    assert verdict.answer == "Can't say"
    assert why in verdict.why
    assert [row.gain for row in verdict.grades] == [None, None]
    assert verdict.level is None


# The service level.


def cheapest(fees, price="400", cards=1):
    found = worth.cheapest_level(fees, "PSA", Decimal(price), cards)
    return found and found.service_level


def test_the_cheapest_level_that_fits_is_used():
    fees = [
        level("5", name="closed", open=False),
        level("6", name="members", members=True),
        level("7", name="bulk", minimum=15),
        level("8", name="low", max_value="399"),
        level("9", name="other", company="TAG"),
        level("20", name="exact", max_value="400"),
        level("30", name="any"),
    ]

    assert cheapest(fees) == "exact"
    assert cheapest(fees, price="401") == "any"
    assert cheapest(fees, cards=15) == "bulk"
    assert cheapest(fees[:4]) is None


def test_the_level_is_picked_by_the_allowed_grades_price():
    fees = [level("10", max_value="250"), level("50", name="Standard")]

    verdict = judge(graded("10", "500"), graded("9", "200"), fees=fees)

    assert verdict.level.service_level == "Standard"
    assert [row.gain for row in verdict.grades] == [350, 50]


def test_no_level_for_the_card_means_cant_say():
    verdict = judge(
        graded("10", "5000"), graded("9", "900"), fees=[level(max_value="500")]
    )

    assert verdict.answer == "Can't say"
    assert "No open service level takes a card worth $5,000.00" in verdict.why


# Which company is listed first.


def test_the_best_answer_comes_first_then_the_biggest_gain():
    def verdict(company, answer, made=None):
        row = worth.Graded(Decimal(10), gain=None if made is None else Decimal(made))
        return worth.Verdict(company, answer, grades=(row,))

    listed = worth.best_first(
        [
            verdict("a", "Not worth it", "-5"),
            verdict("b", "Can't say"),
            verdict("c", "Only if it gets a 10", "900"),
            verdict("d", "Worth it", "10"),
            verdict("e", "Too close to call", "800"),
            verdict("f", "Worth it", "20"),
        ]
    )

    assert [v.company for v in listed] == ["f", "d", "c", "e", "a", "b"]


# Charizard as it was on 2026-12-24, against the fees the migrations load.


@pytest.mark.django_db
@pytest.mark.parametrize(
    "allowed, lower, answer, service, gains",
    [
        (
            graded("10", "9900", 43), graded("9", "3029.07", 247),
            "Worth it", "Premier", ["7074.69", "1114.15"],
        ),
        (
            graded("9", "3029.07", 247), graded("8", "1198.20", 319),
            "Only if it gets a 9", "Super Express", ["1364.15", "-224.13"],
        ),
    ],
)
def test_charizard(allowed, lower, answer, service, gains):
    verdict = judge(
        allowed, lower, raw="1019.67",
        fees=list(GradingFee.objects.all()), order=worth.Order(),
    )

    assert (verdict.answer, verdict.level.service_level) == (answer, service)
    assert [round(row.gain, 2) for row in verdict.grades] == [Decimal(g) for g in gains]


@pytest.mark.django_db
def test_psa_bulk_is_members_only_and_never_picked():
    bulk = GradingFee.objects.get(members_only=True)

    assert (bulk.company, bulk.service_level) == ("PSA", "Bulk")
    fees = list(GradingFee.objects.all())
    assert worth.cheapest_level(fees, "PSA", Decimal(100), 50).service_level == "Value"


# Breaking even, for a grade with no price.


@pytest.mark.django_db
@pytest.mark.parametrize(
    "company, service, price",
    [
        ("PSA", "Value", "80.91"),  # 0.23 + (39.99 + 30) / 0.8675
        ("Beckett", "Express", "126.97"),
        ("TAG", "Standard", "103.92"),  # the cheaper levels need 5 or 10 cards
    ],
)
def test_break_even_for_a_23_cent_card(company, service, price):
    verdict = worth.judge(
        company,
        (graded("10", None), graded("9", None)),
        raw_price=Decimal("0.23"),
        near_mint=True,
        fees=list(GradingFee.objects.all()),
        order=worth.Order(),
    )

    for row in verdict.grades:
        assert round(row.break_even, 2) == Decimal(price)
        assert row.break_even_level.service_level == service
    assert verdict.answer == "Can't say"


def test_nothing_is_gained_or_lost_at_the_break_even_price():
    order = worth.Order(cards=3)
    price = worth.break_even(Decimal(50), Decimal(20), order)

    assert round(worth.gain(price, Decimal(50), Decimal(20), order), 9) == 0


def test_the_break_even_level_must_take_a_card_worth_that_much():
    fees = [level("10", max_value="100", name="low"), level("40", name="high")]

    # At $95 raw, breaking even takes $105, which "low" won't accept.
    price, used = worth.break_even_level(fees, "PSA", Decimal(95), FREE)

    assert (price, used.service_level) == (135, "high")
    assert worth.break_even_level(fees[:1], "PSA", Decimal(95), FREE) is None


@pytest.mark.parametrize(
    "kwargs", [{"raw": None}, {"near_mint": False}, {"fees": []}]
)
def test_no_break_even_without_the_sums_to_work_it_out(kwargs):
    verdict = judge(graded("10", None), **kwargs)

    assert verdict.grades[0].break_even is None


def test_a_selling_fee_of_everything_has_no_break_even():
    order = worth.Order(selling_fee=Decimal(100))

    verdict = judge(graded("10", None), order=order)

    assert verdict.grades[0].break_even is None
