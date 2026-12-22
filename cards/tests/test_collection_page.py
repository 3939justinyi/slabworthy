import pytest
from django.urls import reverse
from django.utils.http import urlencode

from cards.models import CollectionItem

from .test_queries import add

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
        add(user, f"Card {n}", price="1.00")

    # Session, user, items, total, types and "any cards?", however many rows.
    with django_assert_max_num_queries(8):
        client.get(URL)


def test_each_price_shows_its_date(client, user):
    add(user, "Pikachu", price="10.00")

    page = client.get(URL).content.decode()

    assert "as of Dec 7, 2026" in page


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
