import datetime
import re
from decimal import Decimal

import pytest
from django.urls import reverse
from django.utils.http import urlencode

from cards.models import CollectionItem, PriceSnapshot

from .test_grading import borders, saved_check
from .test_queries import TODAY, add

URL = reverse("my_collection")


@pytest.fixture
def user(client, django_user_model):
    user = django_user_model.objects.create_user(username="ash")
    client.force_login(user)
    return user


def item_url(item, next_url):
    return f"{reverse('item', args=[item.pk])}?{urlencode({'next': next_url})}"


def edit(client, item, **changes):
    data = {"quantity": item.quantity, "condition": item.condition, "notes": item.notes}
    return client.post(reverse("item", args=[item.pk]), data | changes)


def test_page_shows_prices_and_total(client, user):
    add(user, "Pikachu", price="1200.50", quantity=2)
    add(user, "Potion")

    page = client.get(URL).content.decode()

    assert "$1,200.50 each" in page
    assert "No price" in page
    assert "$2,401.00" in page
    assert "1 card with no price left out" in page


def test_url_parameters_filter_and_stay_in_the_form(client, user):
    add(user, "Pikachu", price="10.00")
    add(user, "Charizard", price="100.00")

    response = client.get(URL, {"search": "char", "min_price": "50", "sort": "price_low"})

    assert [i.card.name for i in response.context["items"]] == ["Charizard"]
    page = response.content.decode()
    assert 'value="char"' in page
    assert 'value="price_low" selected' in page


def test_htmx_request_gets_only_the_results(client, user):
    add(user, "Pikachu")

    response = client.get(URL, {"search": "pika"}, headers={"HX-Request": "true"})

    page = response.content.decode()
    assert "Pikachu" in page
    assert "<html" not in page
    assert "HX-Request" in response["Vary"]


def test_bad_filter_values_are_ignored(client, user):
    add(user, "Pikachu")

    response = client.get(URL, {"min_price": "abc", "sort": "nope", "pokemon_type": "99"})

    assert response.status_code == 200
    assert len(response.context["items"]) == 1


def test_edit_quantity_and_notes(client, user):
    item = add(user, "Pikachu")

    response = edit(client, item, quantity=4, notes="From a friend")

    assert response.url == item_url(item, URL)
    item.refresh_from_db()
    assert (item.quantity, item.notes) == (4, "From a friend")


def test_condition_change_merges_matching_rows(client, user):
    near_mint = add(user, "Pikachu", quantity=2)
    damaged = add(user, "Pikachu", condition="DMG", quantity=3)
    CollectionItem.objects.filter(pk=near_mint.pk).update(notes="binder")

    edit(client, damaged, condition="NM", notes="gift")

    kept = CollectionItem.objects.get()
    assert (kept.pk, kept.condition, kept.quantity) == (near_mint.pk, "NM", 5)
    assert kept.notes == "binder\ngift"


def test_different_variants_do_not_merge(client, user):
    add(user, "Pikachu", variant="holo")
    damaged = add(user, "Pikachu", condition="DMG")

    edit(client, damaged, condition="NM")

    assert CollectionItem.objects.count() == 2


def test_zero_quantity_is_rejected(client, user):
    item = add(user, "Pikachu", quantity=2)

    response = edit(client, item, quantity=0)

    assert response.context["form"].errors
    item.refresh_from_db()
    assert item.quantity == 2


def test_remove(client, user):
    item = add(user, "Pikachu")
    url = reverse("remove_item", args=[item.pk])

    assert client.get(url).status_code == 405  # a link can't delete anything
    client.post(url)

    assert not CollectionItem.objects.exists()


def test_another_users_item_cannot_be_seen_edited_or_removed(
    client, user, django_user_model
):
    other = django_user_model.objects.create_user(username="gary")
    item = add(other, "Blastoise", price="5.00")

    assert client.get(reverse("item", args=[item.pk])).status_code == 404
    assert edit(client, item, quantity=9).status_code == 404
    assert client.post(reverse("remove_item", args=[item.pk])).status_code == 404
    item.refresh_from_db()
    assert item.quantity == 1


@pytest.mark.parametrize(
    "next_url, expected",
    [
        ("/collection/?search=pika", "/collection/?search=pika"),
        ("https://evil.example/", URL),
    ],
)
def test_returns_to_the_filtered_view_but_never_off_site(
    client, user, next_url, expected
):
    item = add(user, "Pikachu")

    assert edit(client, item, next=next_url).url == item_url(item, expected)

    # The card page links back there, and removing the card lands there.
    page = client.get(reverse("item", args=[item.pk]), {"next": next_url})
    assert page.context["next"] == expected
    removed = client.post(
        reverse("remove_item", args=[item.pk]), {"next": next_url}
    )
    assert removed.url == expected


def test_query_count_does_not_grow_with_the_collection(
    client, user, django_assert_max_num_queries
):
    for n in range(15):
        item = add(user, f"Card {n}", price="1.00")
        saved_check(item, front=borders(), back=borders())

    # Session, user, types, the page's two, total and summary, then five for the
    # notes: checks, graded prices, limits, flaw rules and fees. However many rows.
    with django_assert_max_num_queries(13):
        client.get(URL)


def test_each_price_shows_its_date(client, user):
    add(user, "Pikachu", price="10.00")

    page = client.get(URL).content.decode()

    assert "Prices as of Dec 7, 2026." in page


def test_filtered_view_also_shows_the_value_of_cards_shown(client, user):
    add(user, "Pikachu", price="10.00", quantity=2)
    add(user, "Charizard", price="100.00")

    unfiltered = client.get(URL, {"sort": "price_low"}).content.decode()
    assert "Value of cards shown" not in unfiltered

    page = client.get(URL, {"search": "pika"}).content.decode()
    assert "$120.00" in page  # the whole collection
    assert page.index("$120.00") < page.index("Value of cards shown")
    assert "<strong>$20.00</strong>" in page


def test_htmx_replaces_the_shown_value_out_of_band(client, user):
    add(user, "Pikachu", price="10.00")
    headers = {"HX-Request": "true"}

    page = client.get(URL, {"search": "pika"}, headers=headers).content.decode()
    assert 'id="shown-value" hx-swap-oob="true"' in page
    assert "<strong>$10.00</strong>" in page

    # Clearing the filter must still send the element, to empty the old value.
    page = client.get(URL, headers=headers).content.decode()
    assert 'id="shown-value" hx-swap-oob="true"' in page
    assert "Value of cards shown" not in page


def test_card_images_load_lazily(client, user):
    item = add(user, "Pikachu")
    item.card.image_url = "https://assets.tcgdex.net/en/base/base1/58"
    item.card.save()

    page = client.get(URL).content.decode()

    assert 'width="245" height="337" loading="lazy"' in page


def shown(response):
    """The names of the entries on the page, in the order they're in."""
    names = re.findall(r"<strong>([A-Z][^<]*?)\s*<", response.content.decode())
    return [name for name in names if name != "No price"]


@pytest.fixture
def twenty(user):
    """Twenty entries, "Card 01" the dearest."""
    for n in range(1, 21):
        add(user, f"Card {n:02}", price=f"{100 - n}.00")
    return [f"Card {n:02}" for n in range(1, 21)]


def test_starts_on_the_binder_with_nine_to_a_page(client, twenty):
    response = client.get(URL, {"sort": "price_high"})

    assert shown(response) == twenty[:9]
    page = response.content.decode()
    assert 'value="binder" autocomplete="off" checked' in page
    assert "Page 1 of 3" in page
    assert 'disabled aria-label="Previous page"' in page
    assert "?sort=price_high&amp;page=2" in page


def test_the_binders_later_pages(client, twenty):
    second = client.get(URL, {"sort": "price_high", "page": 2})
    last = client.get(URL, {"sort": "price_high", "page": 3})

    assert shown(second) == twenty[9:18]
    assert shown(last) == twenty[18:]
    page = last.content.decode()
    assert 'disabled aria-label="Next page"' in page
    assert "?sort=price_high&amp;page=2" in page
    # The pager stays put, and each empty pocket has the shape of a card.
    assert page.count('class="pocket empty"><span class="no-image">') == 7


@pytest.mark.parametrize("number, expected", [("99", "Page 3 of 3"), ("x", "Page 1 of 3")])
def test_a_page_number_that_is_not_there_still_shows_a_page(
    client, twenty, number, expected
):
    assert expected in client.get(URL, {"page": number}).content.decode()


def test_page_links_keep_the_search_and_filters(client, twenty):
    page = client.get(URL, {"search": "card", "min_price": "1"}).content.decode()

    assert "?search=card&amp;min_price=1&amp;page=2" in page


def test_a_change_to_the_search_or_filters_goes_back_to_page_one(client, twenty):
    # HTMX sends the form's fields, and the page number isn't one of them.
    page = client.get(URL, {"page": 3}).content.decode()

    form = page[page.index("<form class=") : page.index("</form>", page.index("<form class="))]
    for name in ("search", "view", "sort", "condition", "pokemon_type", "min_price"):
        assert f'name="{name}"' in form
    assert 'name="page"' not in form


def test_one_page_needs_no_pager(client, user):
    add(user, "Pikachu")

    page = client.get(URL).content.decode()

    assert 'class="pager"' not in page
    assert "pocket empty" not in page


def test_the_list_shows_every_entry_on_one_page(client, twenty):
    response = client.get(URL, {"view": "list", "sort": "price_high"})

    assert shown(response) == twenty
    page = response.content.decode()
    assert page.count('class="list-row"') == 20
    assert 'class="pager"' not in page
    assert 'value="list" autocomplete="off" checked' in page


def test_the_view_is_remembered_for_the_next_visit(client, twenty):
    chosen = client.get(URL, {"view": "list"})
    assert chosen.cookies["view"].value == "list"

    assert 'class="list-row"' in client.get(URL).content.decode()
    # The URL wins over what was remembered, and replaces it.
    client.get(URL, {"view": "binder"})
    assert 'class="pocket-card"' in client.get(URL).content.decode()


def test_only_a_view_in_the_url_is_remembered(client, user):
    add(user, "Pikachu")

    assert "view" not in client.get(URL).cookies
    assert "view" not in client.get(URL, {"view": "grid"}).cookies


def test_the_view_is_not_a_filter(client, user):
    add(user, "Pikachu", price="1.00")

    response = client.get(URL, {"view": "list"})

    assert not response.context["is_filtered"]
    assert "Value of cards shown" not in response.content.decode()


def test_both_views_show_the_same_results(client, user):
    add(user, "Pikachu", price="10.00")
    add(user, "Charizard", price="100.00")

    for view in ("list", "binder"):
        assert shown(client.get(URL, {"view": view, "search": "char"})) == ["Charizard"]


def test_htmx_gets_the_tab_it_asked_for_and_the_sorts_name(client, user):
    add(user, "Pikachu")
    headers = {"HX-Request": "true"}

    page = client.get(URL, {"view": "list", "sort": "price_high"}, headers=headers)

    content = page.content.decode()
    assert 'class="list-row"' in content
    assert '<span id="sort-name" hx-swap-oob="true">Highest price</span>' in content
    assert page.cookies["view"].value == "list"


@pytest.mark.parametrize("view", ["list", "binder"])
def test_a_quantity_shows_only_above_one(client, user, view):
    add(user, "Pikachu", price="10.00")
    assert "×" not in client.get(URL, {"view": view}).content.decode()

    add(user, "Charizard", price="5.00", quantity=4)
    page = client.get(URL, {"view": view}).content.decode()
    assert "×4" in page and "×1" not in page


@pytest.mark.parametrize("view", ["list", "binder"])
def test_a_card_shows_its_own_date_only_when_its_price_is_older(client, user, view):
    add(user, "Pikachu", price="10.00")
    old = add(user, "Charizard")
    week_ago = TODAY - datetime.timedelta(days=7)
    PriceSnapshot.objects.create(
        card=old.card, variant="normal", date=week_ago, price_usd=Decimal("5.00")
    )

    page = client.get(URL, {"view": view}).content.decode()

    assert page.count("Dec 7, 2026") == 1  # the newest, once, at the top
    assert page.count("as of Nov 30, 2026") == 1


def test_the_value_bar_splits_the_total(client, user):
    add(user, "Charizard", price="40.00")
    add(user, "Pikachu", price="15.00", quantity=2)  # 30: worth counts copies
    add(user, "Lugia", price="20.00")
    add(user, "Mew", price="6.00")
    add(user, "Snorlax", price="4.00")
    add(user, "Potion")  # no price, but still one of the other entries

    response = client.get(URL)

    bar = response.context["value_bar"]
    assert [(p["name"], p["percent"]) for p in bar["top"]] == [
        ("Charizard", 40.0),
        ("Pikachu", 30.0),
        ("Lugia", 20.0),
    ]
    assert (bar["others"], bar["others_percent"]) == (3, 10.0)
    page = response.content.decode()
    assert (
        "Charizard is 40 percent of the value, Pikachu 30, Lugia 20, "
        "and 3 more entries 10" in page
    )
    # The third name and the last label share a box as wide as both their parts.
    box = page[page.index('class="last-two"') :]
    assert box.startswith('class="last-two" style="flex-grow: calc(20.0 + 10.0)">')
    assert '<span class="name">Lugia</span>' in box
    assert '<span class="more">3 more entries</span>' in box
    # It's about the whole collection, whatever the search shows.
    assert client.get(URL, {"search": "mew"}).context["value_bar"] == bar


def test_no_value_bar_with_fewer_than_four_prices(client, user):
    for name in ("Charizard", "Pikachu", "Lugia"):
        add(user, name, price="10.00")
    add(user, "Potion")

    assert 'class="value-bar"' not in client.get(URL).content.decode()

    add(user, "Mew", price="1.00")
    assert 'class="value-bar"' in client.get(URL).content.decode()


def test_the_control_names_the_current_sort(client, user):
    add(user, "Pikachu")

    assert '<span id="sort-name">Newest first</span>' in client.get(URL).content.decode()
    page = client.get(URL, {"sort": "price_low"}).content.decode()
    assert '<span id="sort-name">Lowest price</span>' in page
