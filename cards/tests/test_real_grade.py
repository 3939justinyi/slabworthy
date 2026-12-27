"""The grade a card really got: same, lower or higher, and what is kept."""

from decimal import Decimal

import pytest
from django.urls import reverse
from django.utils.html import strip_tags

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


# It came back.


@pytest.fixture
def ash(client, user):
    client.force_login(user)
    return user


def url_of(check, name="came_back"):
    return reverse(name, args=[check.item_id, check.visit])


def page_of(client, url, data=None, **kwargs):
    return " ".join(client.get(url, data, **kwargs).content.decode().split())


def picks(page, name):
    """[(value, whether it's picked)] for one row of radios."""
    found = []
    for part in page.split(f'name="{name}" value="')[1:]:
        value, rest = part.split('"', 1)
        found.append((value, "checked" in rest.split(">")[0]))
    return found


def picked(page, name):
    return [value for value, on in picks(page, name) if on]


def chip(page):
    """What the slab's label says, such as "PSA 9"."""
    label = page.split('<p class="got">')[1].split("</b>")[0]
    return label.replace("<b>", " ").replace("&lt;", "<")


def test_before_a_grade_is_picked(client, ash, item):
    check = checked(item)

    page = page_of(client, url_of(check))

    assert "<h1>It came back</h1> <p>Pick the grade it really got</p>" in page
    assert picked(page, "company") == ["PSA"] and picked(page, "grade") == []
    assert [v for v, _ in picks(page, "grade")] == [
        "10", "9", "8.5", "8", "7.5", "7", "lower",
    ]
    assert chip(page) == "PSA ?"
    assert "Remove this grade" not in page and "How often" not in page
    assert f'href="{reverse("item", args=[item.pk])}?next=' in page
    assert 'class="site-nav"' in page  # the bottom bar


@pytest.mark.parametrize(
    "company, grades, kept",
    [
        ("Beckett", ["10", "9.5", "9", "8.5", "8", "7.5", "7", "lower"], ["9.5"]),
        ("PSA", ["10", "9", "8.5", "8", "7.5", "7", "lower"], []),
        ("TAG", ["10", "9", "8.5", "8", "lower"], []),
    ],
)
def test_a_tap_gets_that_companys_grades_and_saves_nothing(
    client, ash, item, company, grades, kept
):
    check = checked(item)

    page = page_of(
        client,
        url_of(check),
        {"company": company, "grade": "9.5"},
        headers={"HX-Request": "true"},
    )

    assert "<html" not in page and page.startswith('<div id="came-back">')
    assert [v for v, _ in picks(page, "grade")] == grades
    assert picked(page, "company") == [company] and picked(page, "grade") == kept
    assert chip(page) == f"{company} {kept[0] if kept else '?'}"
    assert not RealGrade.objects.exists()


def test_every_button_has_an_id_so_the_keyboard_keeps_its_place(client, ash, item):
    page = page_of(client, url_of(checked(item)))

    ids = [part.split('"')[0] for part in page.split('type="radio" id="')[1:]]
    assert len(ids) == len(set(ids)) == 10
    assert 'hx-target="#came-back"' in page and 'hx-params="company,grade,next"' in page


def test_saving_stays_on_the_page(client, ash, item):
    check = checked(item)

    response = client.post(url_of(check), {"company": "PSA", "grade": "9"})

    assert response.status_code == 302
    assert response["Location"].startswith(url_of(check) + "?next=")
    page = page_of(client, response["Location"])
    today = RealGrade.objects.get().saved_at
    assert f"<p>Saved {today:%b} {today.day}, {today.year}</p>" in page
    assert "The app&#x27;s highest was a PSA 10, so its limit held." in page
    assert chip(page) == "PSA 9" and picked(page, "grade") == ["9"]
    assert "Remove this grade" in page and "How often the app was right" in page


def test_lower_is_saved_as_no_grade(client, ash, item):
    check = checked(item)

    client.post(url_of(check), {"company": "TAG", "grade": "lower"})

    saved = RealGrade.objects.get()
    assert (saved.grade, saved.answer) == (None, "Below TAG 8")
    assert chip(page_of(client, url_of(check))) == "TAG <8"


def test_the_sentence_goes_when_another_grade_is_tapped(client, ash, item):
    check = checked(item)
    save_real_grade(check, "PSA", Decimal(9))

    def tapped(grade):
        data = {"company": "PSA", "grade": grade}
        return page_of(client, url_of(check), data, headers={"HX-Request": "true"})

    assert 'class="said"' in tapped("9") and 'class="said"' not in tapped("8")


@pytest.mark.parametrize(
    "data, problem",
    [
        ({"company": "PSA"}, "Pick the grade it got."),
        ({"company": "PSA", "grade": ""}, "Pick the grade it got."),
        ({"company": "PSA", "grade": "9.5"}, "PSA doesn&#x27;t give that grade."),
        ({"company": "TAG", "grade": "7.5"}, "TAG doesn&#x27;t give that grade."),
        ({"company": "Beckett", "grade": "6"}, "Beckett doesn&#x27;t give that grade."),
        ({"company": "PSA", "grade": "9.0"}, "PSA doesn&#x27;t give that grade."),
        ({"company": "CGC", "grade": "9"}, "Select a valid choice."),
        ({"grade": "9"}, "Pick the company."),
    ],
)
def test_the_server_refuses_a_grade(client, ash, item, data, problem):
    check = checked(item)

    response = client.post(url_of(check), data)

    assert response.status_code == 200
    assert problem in response.content.decode()
    assert not RealGrade.objects.exists()


def test_removing_it(client, ash, item):
    check = checked(item)
    save_real_grade(check, "PSA", Decimal(9))

    assert client.get(url_of(check, "remove_grade")).status_code == 405
    response = client.post(url_of(check, "remove_grade"))

    assert response.status_code == 302 and not RealGrade.objects.exists()


def test_someone_elses_check_is_not_found(client, django_user_model, item):
    check = checked(item)
    save_real_grade(check, "PSA", Decimal(9))
    client.force_login(django_user_model.objects.create_user(username="gary"))

    for response in (
        client.get(url_of(check)),
        client.post(url_of(check), {"company": "PSA", "grade": "8"}),
        client.post(url_of(check, "remove_grade")),
    ):
        assert response.status_code == 404
    assert RealGrade.objects.get().grade == 9
    assert "Pikachu" not in page_of(client, reverse("graded_cards"))


def test_it_needs_a_login(client, item):
    check = checked(item)

    for url in (url_of(check), reverse("graded_cards")):
        assert client.get(url).status_code == 302


@pytest.mark.parametrize("side", ["front", "back"])
def test_a_check_with_one_side_has_no_page(client, ash, item, side):
    check = saved_check(item, **{side: borders()})

    assert client.get(url_of(check)).status_code == 404
    assert client.post(url_of(check), {"company": "PSA", "grade": "9"}).status_code == 404
    assert not RealGrade.objects.exists()


# Graded cards.


def graded(user, name, company, grade, **answers):
    """One more graded card, saved after the ones before it."""
    item = add(user, name)
    save_real_grade(checked(item, **answers), company, grade and Decimal(grade))
    return item


def rows(page):
    """[(name, app's highest, real grade)] from the table."""
    body = page.split("<tbody>")[1].split("</tbody>")[0]
    found = []
    for row in body.split("<tr>")[1:]:
        cells = [strip_tags(c).strip() for c in row.split("</t")[:3]]
        found.append(tuple(" ".join(c.split()) for c in cells))
    return found


def test_it_says_how_often_the_app_was_right(client, ash):
    first = graded(ash, "Abra", "PSA", "10")  # exactly its highest
    graded(ash, "Bulbasaur", "PSA", "9", corners="small")  # higher
    graded(ash, "Cubone", "PSA", "9")  # lower
    graded(ash, "Ditto", "Beckett", "10", corners="none")  # the same, rounded

    page = page_of(client, reverse("graded_cards"))

    assert "<strong>3 of 4</strong>graded no higher than the app allowed" in page
    assert "<strong>2 of 4</strong>got exactly the highest grade it gave" in page
    assert [row[0] for row in rows(page)] == ["Ditto", "Cubone", "Bulbasaur", "Abra"]
    assert f'<a href="{reverse("item", args=[first.pk])}">' in page
    assert "Sample" not in page


def test_it_says_when_only_the_centering_was_judged(client, ash):
    graded(ash, "Abra", "PSA", "9")
    graded(ash, "Cubone", "PSA", "9", edges="none")

    page = page_of(client, reverse("graded_cards"))

    assert page.count("centering only") == 1
    assert "PSA 10<small>centering only</small>" in page.split("Abra")[1]


def test_another_persons_cards_arent_counted(client, ash, django_user_model):
    graded(django_user_model.objects.create_user(username="gary"), "Eevee", "PSA", "9")

    page = page_of(client, reverse("graded_cards"))

    assert "Nothing is back yet." in page and "Eevee" not in page


def test_it_came_back_lists_the_newest_four(client, ash):
    for name in ("Abra", "Bulbasaur", "Cubone", "Ditto"):
        item = graded(ash, name, "PSA", "9")
    page = page_of(client, url_of(item.centering_checks.get()))

    assert len(rows(page)) == 4 and "graded cards</a>" not in page

    newest = graded(ash, "Eevee", "PSA", "9")
    page = page_of(client, url_of(newest.centering_checks.get()))

    assert [row[0] for row in rows(page)] == ["Eevee", "Ditto", "Cubone", "Bulbasaur"]
    assert "<strong>5 of 5</strong>" in page  # every card is counted
    assert f'href="{reverse("graded_cards")}">See all 5 graded cards</a>' in page
    assert len(rows(page_of(client, reverse("graded_cards")))) == 5


def test_my_collection_links_to_it_once_there_is_one(client, ash, item):
    link = f'href="{reverse("graded_cards")}"'
    assert link not in page_of(client, reverse("my_collection"))

    save_real_grade(checked(item), "PSA", Decimal(9))
    assert "See how your graded card did</a>" in page_of(
        client, reverse("my_collection")
    )

    graded(ash, "Eevee", "PSA", "9")
    page = page_of(client, reverse("my_collection"))
    assert f"{link}>See how your 2 graded cards did</a>" in page
