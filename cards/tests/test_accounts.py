import pytest
from django.urls import reverse

PASSWORD = "a-long-test-passphrase-42"


@pytest.mark.django_db
def test_sign_up_creates_user_and_logs_them_in(client, django_user_model):
    response = client.post(
        reverse("signup"),
        {"username": "misty", "password1": PASSWORD, "password2": PASSWORD},
    )

    assert response.status_code == 302
    assert response.url == reverse("my_collection")
    user = django_user_model.objects.get(username="misty")
    assert client.session["_auth_user_id"] == str(user.pk)


@pytest.mark.django_db
def test_log_in_and_log_out(client, django_user_model):
    django_user_model.objects.create_user(username="brock", password=PASSWORD)

    response = client.post(
        reverse("login"), {"username": "brock", "password": PASSWORD}
    )
    assert response.url == reverse("my_collection")
    assert "_auth_user_id" in client.session

    response = client.post(reverse("logout"))
    assert response.url == reverse("login")
    assert "_auth_user_id" not in client.session


@pytest.mark.django_db
@pytest.mark.parametrize("page", ["login", "signup"])
def test_public_pages_show_disclaimer(client, page):
    response = client.get(reverse(page))

    assert response.status_code == 200
    assert "affiliated with The Pokémon Company" in response.content.decode()
