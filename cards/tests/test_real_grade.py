"""The grade a card really got: same, lower or higher, and what is kept."""

from decimal import Decimal

import pytest
from django.urls import reverse

from cards import real_grade
from cards.collection import remove_real_grade, save_real_grade, update_item
from cards.models import CenteringStandard, FlawRule, RealGrade

from .test_grading import borders, saved_check
from .test_queries import add

pytestmark = pytest.mark.django_db

# Every outcome, with the exact words shown. "below 7" and "Lower" mean under the
# lowest grade the app lists for that company.
# (company, app's highest, real grade, outcome, answer, sentence)
CASES = [
    ("PSA", "10", "10", "same", "PSA 10",
     "That's the highest grade the app gave it."),
    ("PSA", "10", "9", "lower", "PSA 9",
     "The app's highest was a PSA 10, so its limit held."),
    ("PSA", "9", "8.5", "lower", "PSA 8.5",
     "The app's highest was a PSA 9, so its limit held."),
    ("PSA", "8", "9", "higher", "PSA 9",
     "The app's highest was a PSA 8, so the app was wrong."),
    ("PSA", "8", "8.5", "same", "PSA 8.5",
     "The app's highest was a PSA 8, and it counts an 8.5 as an 8."),
    ("Beckett", "9.5", "10", "same", "Beckett 10",
     "The app's highest was a Beckett 9.5, and it counts a 10 as a 9.5."),
    ("TAG", "8.5", "8.5", "same", "TAG 8.5",
     "That's the highest grade the app gave it."),
    ("PSA", "10", "Lower", "lower", "Below PSA 7",
     "The app's highest was a PSA 10, so its limit held."),
    ("PSA", "below 7", "Lower", "same", "Below PSA 7",
     "The app said below a PSA 7, and it was."),
    ("PSA", "below 7", "7.5", "higher", "PSA 7.5",
     "The app said below a PSA 7, so the app was wrong."),
]
# Front left to right, as the bigger share, that the centering then allows.
CENTERING = {
    ("PSA", "10"): 50, ("PSA", "9"): 58, ("PSA", "8"): 63,
    ("PSA", "below 7"): 90, ("Beckett", "9.5"): 50, ("TAG", "8.5"): 61,
}


def grade_of(words):
    """"9" as a Decimal, and "Lower" or "below 7" as None."""
    return None if words in ("Lower", "below 7") else Decimal(words)


@pytest.fixture
def user(django_user_model):
    return django_user_model.objects.create_user(username="ash")


@pytest.fixture
def item(user):
    return add(user, "Pikachu")


def checked(item, front=50, **answers):
    """A check with both sides, allowing the top grades unless front says."""
    check = saved_check(item, front=borders(front), back=borders())
    for area, answer in answers.items():
        setattr(check, area, answer)
    check.save()
    return check


@pytest.mark.parametrize("company, app, real, outcome, answer, sentence", CASES)
def test_each_case(item, company, app, real, outcome, answer, sentence):
    check = checked(item, CENTERING[company, app])

    saved = save_real_grade(check, company, grade_of(real))

    assert saved.app_highest == grade_of(app)
    assert saved.outcome == outcome
    assert saved.answer == answer
    assert saved.sentence == sentence


@pytest.mark.parametrize(
    "company, lowest, grades",
    [
        ("PSA", 7, ["10", "9", "8.5", "8", "7.5", "7"]),
        ("Beckett", 7, ["10", "9.5", "9", "8.5", "8", "7.5", "7"]),
        ("TAG", 8, ["10", "9", "8.5", "8"]),
    ],
)
def test_the_grades_a_slab_can_have(company, lowest, grades):
    found = real_grade.slab_grades(company, Decimal(lowest))

    assert [real_grade.number(g) for g in found] == grades


@pytest.mark.parametrize(
    "grade, listed, counted",
    [
        ("8.5", [10, 9, 8, 7], 8),  # a PSA 8.5
        ("10", ["9.5", 9, 8, 7], "9.5"),  # a Beckett 10
        ("7.5", [10, 9, 8], None),
        (None, [10, 9], None),
    ],
)
def test_a_real_grade_rounds_down_to_one_the_app_lists(grade, listed, counted):
    listed = [Decimal(one) for one in listed]

    found = real_grade.counted(grade and Decimal(grade), listed)

    assert found == (counted and Decimal(counted))


def test_the_self_check_counts(item):
    check = checked(item, corners="small")  # holds PSA to an 8

    saved = save_real_grade(check, "PSA", Decimal(9))

    assert (saved.app_highest, saved.outcome) == (8, "higher")


def change_the_limit_and_the_rule():
    """So that the app would now say less than a PSA 10 for a perfect card."""
    CenteringStandard.objects.filter(company="PSA", grade=10).update(front_limit=50)
    CenteringStandard.objects.filter(company="PSA", grade=7).update(grade=6)
    FlawRule.objects.filter(company="PSA", area="corners", answer="small").update(
        best_grade=6
    )


def test_an_old_result_stays_after_a_limit_and_a_rule_change(item):
    check = checked(item, 52, corners="small")
    before = save_real_grade(check, "PSA", Decimal(8))
    change_the_limit_and_the_rule()

    again = save_real_grade(check, "PSA", Decimal(8))  # the same grade

    after = RealGrade.objects.get()
    assert (again.pk, again.saved_at) == (before.pk, before.saved_at)
    assert (after.app_highest, after.app_lowest, after.outcome) == (8, 7, "same")
    assert after.sentence == "That's the highest grade the app gave it."


@pytest.mark.parametrize("company, grade", [("PSA", 9), ("Beckett", 8)])
def test_a_different_grade_is_worked_out_afresh(item, company, grade):
    check = checked(item, 52, corners="small")
    first = save_real_grade(check, "PSA", Decimal(8))
    change_the_limit_and_the_rule()

    saved = save_real_grade(check, company, Decimal(grade))

    assert RealGrade.objects.count() == 1 and saved.pk == first.pk
    assert saved.saved_at > first.saved_at
    if company == "PSA":
        assert (saved.app_highest, saved.app_lowest, saved.outcome) == (6, 6, "higher")


def test_removing_it_leaves_the_check(item):
    check = checked(item)
    save_real_grade(check, "PSA", Decimal(9))

    remove_real_grade(check)

    assert not RealGrade.objects.exists()
    assert item.centering_checks.count() == 1


def test_it_follows_its_check_when_two_entries_merge(user, item):
    other = add(user, "Pikachu", condition="LP")
    save_real_grade(checked(other), "PSA", Decimal(9))

    kept = update_item(other, quantity=1, condition="NM", notes="")

    assert kept.pk == item.pk
    assert RealGrade.objects.get().centering_check.item == item


# The admin.


@pytest.fixture
def admin(client, django_user_model):
    client.force_login(django_user_model.objects.create_superuser(username="boss"))
    return client


def admin_url(name, *args):
    return reverse(f"admin:cards_realgrade_{name}", args=args)


def test_the_admin_adds_one_by_the_same_rules(admin, item):
    check = checked(item)
    one_side = saved_check(item, front=borders())

    page = admin.get(admin_url("add")).content.decode()
    response = admin.post(
        admin_url("add"),
        {"centering_check": check.pk, "company": "PSA", "grade": "9"},
    )

    assert f'value="{check.pk}"' in page and f'value="{one_side.pk}"' not in page
    assert response.status_code == 302
    saved = RealGrade.objects.get()
    assert (saved.app_highest, saved.app_lowest, saved.outcome) == (10, 7, "lower")
    assert "PSA 9" in admin.get(admin_url("changelist")).content.decode()


def test_the_admin_keeps_an_unchanged_grades_result(admin, item):
    saved = save_real_grade(checked(item), "PSA", Decimal(9))
    change_the_limit_and_the_rule()
    url = admin_url("change", saved.pk)

    admin.post(url, {"company": "PSA", "grade": "9"})
    assert RealGrade.objects.get().app_highest == 10

    admin.post(url, {"company": "PSA", "grade": "8"})
    assert RealGrade.objects.get().app_highest == 10  # the card is still 50/50
    assert RealGrade.objects.get().app_lowest == 6  # worked out again


def test_the_admin_refuses_a_grade_the_company_doesnt_give(admin, item):
    check = checked(item)

    response = admin.post(
        admin_url("add"),
        {"centering_check": check.pk, "company": "PSA", "grade": "9.5"},
    )

    assert "PSA doesn&#x27;t give that grade." in response.content.decode()
    assert not RealGrade.objects.exists()
