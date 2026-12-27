"""The header's sun or moon button, the bottom bar and the stylesheet."""

import re
from pathlib import Path

import pytest
from django.urls import reverse

from .test_queries import add

MODE = reverse("set_mode")
CSS = Path(__file__).parents[1] / "static" / "cards" / "slabworthy.css"


def button(mode):
    return f'name="mode" value="{mode}"'


def test_until_a_mode_is_chosen_the_page_follows_the_phone(client, db):
    page = client.get("/").content.decode()

    assert "data-theme" not in page
    assert button("light") in page and button("dark") in page


@pytest.mark.parametrize("mode, other", [("dark", "light"), ("light", "dark")])
def test_the_button_switches_and_is_remembered(client, db, mode, other):
    back = "http://testserver/login/"

    response = client.post(MODE, {"mode": mode}, headers={"referer": back})

    assert response.url == back
    assert response.cookies["mode"]["max-age"] == 365 * 24 * 60 * 60
    page = client.get(reverse("login")).content.decode()
    assert f'<html lang="en" data-theme="{mode}">' in page
    assert button(other) in page and button(mode) not in page


@pytest.mark.parametrize("referer", ["", "https://evil.example/collection/"])
def test_the_button_never_leads_off_site(client, db, referer):
    response = client.post(MODE, {"mode": "dark"}, headers={"referer": referer})

    assert response.url == reverse("home")


def test_only_a_post_with_a_known_mode_changes_it(client, db):
    assert client.get(MODE).status_code == 405
    response = client.post(MODE, {"mode": "purple"})

    assert response.status_code == 400
    assert "mode" not in client.cookies


def test_a_made_up_cookie_is_ignored(client, db):
    client.cookies["mode"] = '"><script>'

    assert "data-theme" not in client.get("/").content.decode()


def test_the_check_page_has_no_button(client, django_user_model):
    # Pressing it reloads the page, which would clear the photos being checked.
    user = django_user_model.objects.create_user(username="ash")
    client.force_login(user)
    item = add(user, "Pikachu")

    page = client.get(reverse("centering", args=[item.pk])).content.decode()

    assert MODE not in page
    assert MODE in client.get(reverse("item", args=[item.pk])).content.decode()


def test_add_card_has_no_button(client, django_user_model):
    # Pressing it reloads the page, which would clear a photo's matches.
    client.force_login(django_user_model.objects.create_user(username="ash"))

    assert MODE not in client.get(reverse("add_card_search")).content.decode()


def declared(selector):
    """What the stylesheet's rule that begins with this selector declares."""
    css = CSS.read_text()
    return re.search(rf"^{re.escape(selector)} \{{([^}}]*)\}}", css, re.MULTILINE)[1]


def test_a_sticker_may_take_a_second_line():
    assert "nowrap" not in declared(".sticker")


def test_the_third_name_is_cut_only_by_the_label():
    # No width of its own, so it takes what's left beside a label that's whole.
    assert "width: 0" in declared(".last-two .name")
    assert "min-width: max-content" in declared(".last-two")
    assert "nowrap" in declared(".last-two .more")


def test_the_bar_links_are_only_for_someone_logged_in(client, django_user_model):
    assert 'class="site-nav"' not in client.get("/").content.decode()

    client.force_login(django_user_model.objects.create_user(username="ash"))
    page = client.get(reverse("add_card_search")).content.decode()

    assert f'href="{reverse("add_card_search")}" aria-current="page"' in page
    assert f'href="{reverse("guide")}"' in page


def test_the_stylesheet_takes_every_color_from_its_list():
    """Colors are written once, at the top. The rest only names them."""
    after_the_list = CSS.read_text().split("--lift:", 1)[1].split("}", 1)[1]

    assert not re.findall(r"#[0-9a-fA-F]{3,8}\b|\brgba?\(|\bhsla?\(", after_the_list)


def test_focus_rings_contrast_with_what_they_sit_on():
    # Mint on a white panel is hard to see.
    css = CSS.read_text()

    self_check = css.split(".asks .pick:has(input:focus-visible)")[1].split("}")[0]
    panel = css.split(".answer button:focus-visible, .answer a.need:focus-visible")[1]

    assert "var(--good)" in self_check
    assert "var(--on-answer)" in panel.split("}")[0]


def test_the_header_links_are_tall_enough_to_tap():
    rule = CSS.read_text().split("a.header-link {")[1].split("}")[0]

    assert "min-height: 44px" in rule
