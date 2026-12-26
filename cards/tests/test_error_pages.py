"""Our Not Found and Server Error pages, which visitors see with DEBUG off."""

from django.db import OperationalError, connection
from django.template.loader import render_to_string
from django.urls import reverse

from .test_queries import add


def database_down(execute, sql, params, many, context):
    raise OperationalError("the database is down")


def test_an_address_that_leads_nowhere_gets_our_page(client, db):
    response = client.get("/nothing-here/")

    assert response.status_code == 404
    page = response.content.decode()
    assert "Page not found" in page and "cards/slabworthy.css" in page
    assert "Go to the home page" in page


def test_another_users_card_gets_it_too(client, django_user_model):
    client.force_login(django_user_model.objects.create_user(username="ash"))
    other = django_user_model.objects.create_user(username="gary")

    response = client.get(reverse("item", args=[add(other, "Blastoise").pk]))

    assert response.status_code == 404
    page = response.content.decode()
    assert "Page not found" in page and "Go to My Collection" in page


def test_the_server_error_page_shows_with_the_database_down(
    client, django_user_model
):
    client.force_login(django_user_model.objects.create_user(username="ash"))
    client.raise_request_exception = False

    # Even reading the session fails, as it would.
    with connection.execute_wrapper(database_down):
        response = client.get(reverse("my_collection"))

    assert response.status_code == 500
    page = response.content.decode()
    assert "Something went wrong" in page
    assert "pico.min.css" in page and "cards/slabworthy.css" in page


def test_the_server_error_page_stands_alone():
    # With no database mark, pytest-django fails this if anything runs a query.
    page = render_to_string("500.html")

    assert "Something went wrong" in page
    assert reverse("set_mode") not in page  # base.html's button isn't there
