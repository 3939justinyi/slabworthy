"""The settings that only matter in production."""

import os
import re
import subprocess
import sys

import pytest
from django.conf import settings
from django.test import Client
from django.urls import reverse


def manage(*args, check=True, **env):
    """Run manage.py in a fresh process, with production-style variables."""
    production = {
        "SECRET_KEY": "only-for-this-test-" + "abcdefghij" * 4,
        "DATABASE_URL": "sqlite:///:memory:",
        "DEBUG": "",  # set, so a local .env can't turn it on
        "ALLOWED_HOSTS": "",
        "CSRF_TRUSTED_ORIGINS": "",
        "RAILWAY_PUBLIC_DOMAIN": "slabworthy.up.railway.app",
        "SECURE_HSTS_SECONDS": "3600",
    }
    result = subprocess.run(
        [sys.executable, "manage.py", *args],
        cwd=settings.BASE_DIR,
        env=os.environ | production | env,
        capture_output=True,
        text=True,
        check=check,
    )
    return result.stdout + result.stderr


def test_deploy_check_has_only_the_accepted_warnings():
    output = manage("check", "--deploy")

    # W005 and W021: HSTS for subdomains and browser preload lists are hard to
    # undo, so they wait until the site has its own domain.
    assert set(re.findall(r"\((\w+\.[WE]\d+)\)", output)) == {
        "security.W005",
        "security.W021",
    }


def test_production_settings_on_railway():
    code = (
        "from django.conf import settings as s;"
        "print(s.DEBUG, s.ALLOWED_HOSTS, s.CSRF_TRUSTED_ORIGINS)"
    )

    output = manage("shell", "-v0", "-c", code)

    assert output.strip() == (
        "False ['healthcheck.railway.app', 'slabworthy.up.railway.app'] "
        "['https://slabworthy.up.railway.app']"
    )


def test_health_check_answers_without_a_redirect(client, settings):
    settings.SECURE_SSL_REDIRECT = True
    # Exactly what Railway sends: plain HTTP and its own host name. The allowed
    # hosts are the real ones from settings.py.
    host = {"host": "healthcheck.railway.app"}

    response = client.get("/healthz/", secure=False, headers=host)

    assert response.status_code == 200
    assert client.get(reverse("login"), headers=host).status_code == 301


@pytest.mark.parametrize("name", ["SECRET_KEY", "DATABASE_URL"])
def test_refuses_to_start_without(name):
    # Empty rather than deleted, so a local .env can't fill it back in.
    output = manage("check", check=False, **{name: ""})

    assert f"ImproperlyConfigured: Set the {name} environment variable." in output


def test_form_posts_pass_csrf_behind_the_proxy(db):
    client = Client(enforce_csrf_checks=True)
    client.get(reverse("login"))
    data = {
        "csrfmiddlewaretoken": client.cookies["csrftoken"].value,
        "username": "nobody",
        "password": "wrong",
    }
    origin = {"host": "testserver", "origin": "https://testserver"}

    # 200 means the form was processed; 403 means CSRF refused it.
    forwarded = origin | {"x-forwarded-proto": "https"}
    assert client.post(reverse("login"), data, headers=forwarded).status_code == 200
    assert client.post(reverse("login"), data, headers=origin).status_code == 403
