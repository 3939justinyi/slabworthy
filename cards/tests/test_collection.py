from django.urls import reverse

from cards.models import Card, CollectionItem, Variant


def make_card(tcgdex_id, name):
    return Card.objects.create(
        tcgdex_id=tcgdex_id,
        name=name,
        set_id="base1",
        set_name="Base Set",
        number=tcgdex_id.split("-")[1],
        supertype=Card.Supertype.POKEMON,
    )


def test_logged_out_user_is_redirected_to_log_in(client):
    url = reverse("my_collection")

    response = client.get(url)

    assert response.status_code == 302
    assert response.url == f"{reverse('login')}?next={url}"


def test_user_never_sees_another_users_items(client, django_user_model):
    ash = django_user_model.objects.create_user(username="ash")
    gary = django_user_model.objects.create_user(username="gary")
    pikachu = make_card("base1-58", "Pikachu")
    blastoise = make_card("base1-2", "Blastoise")

    ash_item = CollectionItem.objects.create(
        user=ash, card=pikachu, variant=Variant.NORMAL
    )
    gary_items = [
        CollectionItem.objects.create(user=gary, card=blastoise, variant=Variant.HOLO),
        # The same card Ash owns: Gary's copy must still stay hidden from Ash.
        CollectionItem.objects.create(
            user=gary, card=pikachu, variant=Variant.NORMAL, quantity=7
        ),
    ]

    client.force_login(ash)
    response = client.get(reverse("my_collection"))
    assert list(response.context["items"]) == [ash_item]
    assert "Pikachu" in response.content.decode()
    assert "Blastoise" not in response.content.decode()

    client.force_login(gary)
    response = client.get(reverse("my_collection"))
    assert set(response.context["items"]) == set(gary_items)
