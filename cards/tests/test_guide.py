"""The grading guide, which shows the limits and flaw rules in the database."""

import datetime

import pytest
from django.urls import reverse

from cards.models import CenteringStandard, FlawRule

from .test_grading import borders, saved_check
from .test_queries import add

pytestmark = pytest.mark.django_db

URL = reverse("guide")


@pytest.fixture
def user(client, django_user_model):
    user = django_user_model.objects.create_user(username="ash")
    client.force_login(user)
    return user


def guide(client):
    return " ".join(client.get(URL).content.decode().split())


def rows(page):
    """Every table row, as the text of its cells."""
    found = []
    for row in page.split("<tr>")[1:]:
        row = row.split("</tr>")[0].replace("<br>", " ")
        cells = []
        for cell in row.split("</t")[:-1]:
            text = cell.rsplit("<th", 1)[-1].rsplit("<td", 1)[-1]
            text = text.split(">", 1)[1]
            tags = ("<small>", "</small>", "</span>", '<span class="nowrap">',
                    '<span class="for-screen-readers">')
            for tag in tags:
                text = text.replace(tag, "")
            cells.append(text.strip())
        found.append(cells)
    return found


def test_anyone_can_read_it(client):
    response = client.get(URL)

    assert response.status_code == 200
    page = response.content.decode()
    assert "Grading guide" in page and "checked Dec 27, 2026" in page
    assert 'class="site-nav"' not in page
    assert f'href="{URL}" aria-current="page"' in page


def test_the_centering_table_shows_the_limits(client):
    table = rows(guide(client).split('class="limits">')[1].split("</table>")[0])

    assert table == [
        ["Grade", "PSA", "Beckett", "TAG"],
        ["10", "55/45 back 75/25", "55/45 back 60/40 for a 9.5", "55/45 back 65/35"],
        ["9", "60/40 back 90/10", "55/45 back 70/30", "60/40 back 75/25"],
        ["8", "65/35 back 90/10", "60/40 back 80/20", "65/35 back 95/5"],
    ]


def test_the_flaw_tables_show_the_rules(client):
    table = rows(guide(client))

    assert ["1 or 2 whitened", "8", "8", "9"] in table
    assert ["Easy to see", "below 7", "8", "8.5"] in table
    assert ["Dent or crease", "below 7", "below 7", "below 8"] in table


def test_it_shows_what_is_in_the_database(client):
    CenteringStandard.objects.filter(company="TAG", grade=10).update(front_limit=51)
    FlawRule.objects.filter(company="PSA", area="corners", answer="small").update(
        best_grade=9, reason="Changed in the admin."
    )
    FlawRule.objects.filter(company="PSA").update(source_url="https://example.com/psa")
    FlawRule.objects.update(date_checked=datetime.date(2027, 3, 1))

    page = guide(client)

    assert "51/49" in page
    assert ["1 or 2 whitened", "9", "8", "9"] in rows(page)
    assert "PSA. Changed in the admin." in page
    assert 'href="https://example.com/psa">PSA rules</a>' in page
    assert "checked Mar 1, 2027" in page


def test_one_rule_checked_again_doesnt_redate_the_page(client):
    FlawRule.objects.filter(company="TAG").update(date_checked=datetime.date(2027, 3, 1))

    assert "checked Dec 27, 2026" in guide(client)


def test_it_says_what_is_asked_of_one_direction_and_how_psa_counts(client):
    page = guide(client)

    assert "Beckett&#x27;s 9.5 also needs one direction at 50/50." in page
    assert "PSA also counts flaws. A 9 allows one and an 8 allows two." in page


def test_it_is_linked_from_the_landing_page(client):
    assert f'href="{URL}">Read the grading guide</a>' in client.get("/").content.decode()


def test_the_header_and_bar_link_to_it(client, user):
    page = client.get(reverse("add_card_search")).content.decode()

    nav = page.split('class="site-nav"')[1].split("</nav>")[0]
    assert f'href="{URL}">Guide</a>' in nav
    assert f'href="{URL}" aria-current="page">Guide</a>' in client.get(URL).content.decode()


def test_the_answer_panel_opens_it(client, user):
    item = add(user, "Pikachu")
    saved_check(item, front=borders(), back=borders())

    page = client.get(reverse("item", args=[item.pk])).content.decode()

    assert f'href="{URL}">See what each grade needs</a>' in page
