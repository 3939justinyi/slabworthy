from datetime import timedelta

import pytest
from axes.models import AccessAttempt
from django.urls import reverse
from django.utils import timezone

from cards.security import client_ip

PASSWORD = "a-long-test-passphrase-42"
PROXY = "10.0.0.1"  # every request arrives from the proxy's address


@pytest.fixture(autouse=True)
def users(django_user_model):
    for name in ("ash", "gary"):
        django_user_model.objects.create_user(username=name, password=PASSWORD)


def log_in(client, username="ash", password="wrong", ip="203.0.113.5", url=None):
    return client.post(
        url or reverse("login"),
        {"username": username, "password": password},
        REMOTE_ADDR=PROXY,
        headers={"x-real-ip": ip},
    )


def fail(client, times, **kwargs):
    return [log_in(client, **kwargs).status_code for _ in range(times)]


def test_fifth_failure_locks_even_the_right_password(client):
    assert fail(client, 5) == [200, 200, 200, 200, 429]

    response = log_in(client, password=PASSWORD)

    assert response.status_code == 429
    assert "Wait 15 minutes" in response.content.decode()
    assert "_auth_user_id" not in client.session


def test_lock_covers_one_username_and_ip_pair(client):
    fail(client, 5)

    # The same username from elsewhere, and another username from the same place.
    assert log_in(client, password=PASSWORD, ip="198.51.100.7").status_code == 302
    client.logout()
    assert log_in(client, username="gary", password=PASSWORD).status_code == 302


def test_lock_ends_after_15_minutes(client):
    fail(client, 5)
    fail(client, 3)  # trying while locked must not extend the wait
    AccessAttempt.objects.update(
        attempt_time=timezone.now() - timedelta(minutes=16)
    )

    assert log_in(client, password=PASSWORD).status_code == 302


def test_success_clears_earlier_failures(client):
    fail(client, 4)
    log_in(client, password=PASSWORD)
    client.logout()

    assert fail(client, 4) == [200, 200, 200, 200]


def test_admin_login_is_limited_too(client):
    codes = fail(client, 5, url=reverse("admin:login"))

    assert codes[-1] == 429


def test_visitor_ip_comes_from_x_real_ip(client):
    log_in(client, ip="203.0.113.5")

    assert AccessAttempt.objects.get().ip_address == "203.0.113.5"


def test_ip_falls_back_to_remote_addr(rf):
    assert client_ip(rf.get("/", REMOTE_ADDR="192.0.2.1")) == "192.0.2.1"
    request = rf.get("/", REMOTE_ADDR=PROXY, headers={"x-real-ip": "203.0.113.5"})
    assert client_ip(request) == "203.0.113.5"
