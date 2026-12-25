import copy

import pytest
import requests
from django.core.cache import cache

from cards import tcgdex

SETS = [
    {"id": "swsh3", "name": "Darkness Ablaze"},
    {"id": "sv01", "name": "Scarlet & Violet"},
]

# Trimmed from a real TCGdex response.
FURRET = {
    "id": "swsh3-136",
    "localId": "136",
    "name": "Furret",
    "category": "Pokemon",
    "rarity": "Uncommon",
    "types": ["Colorless"],
    "image": "https://assets.tcgdex.net/en/swsh/swsh3/136",
    "set": {"id": "swsh3", "name": "Darkness Ablaze"},
    "variants": {
        "firstEdition": False,
        "holo": False,
        "normal": True,
        "reverse": True,
        "wPromo": False,
    },
    "pricing": {
        "tcgplayer": {
            "unit": "USD",
            "normal": {"marketPrice": 0.26, "lowPrice": 0.02},
            "reverse-holofoil": {"marketPrice": 0.42, "lowPrice": 0.17},
        }
    },
}


class FakeResponse:
    def __init__(self, data, status_code=200):
        self.data = data
        self.status_code = status_code

    def json(self):
        return copy.deepcopy(self.data)

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(f"{self.status_code}")


class FakeTCGdex:
    """Stands in for requests.get. Tests change .responses to set up a case."""

    def __init__(self):
        self.responses = {
            "sets": SETS,
            "series/tcgp": {"sets": [{"id": "A1"}, {"id": "P-A"}]},
            "cards": [],
            "cards/swsh3-136": copy.deepcopy(FURRET),
        }
        self.calls = []
        self.error = None

    def get(self, url, params=None, timeout=None):
        assert timeout, "every TCGdex request needs a timeout"
        path = url.removeprefix(tcgdex.BASE_URL + "/")
        self.calls.append((path, params))
        if self.error:
            raise self.error
        if path not in self.responses:
            return FakeResponse({}, status_code=404)
        return FakeResponse(self.responses[path])


def pytest_addoption(parser):
    parser.addoption(
        "--live", action="store_true", help="also run tests against the real APIs"
    )


@pytest.fixture(autouse=True)
def no_network(request, monkeypatch):
    """Any request a test forgot to fake fails loudly."""
    cache.clear()
    if request.node.get_closest_marker("live") and request.config.getoption("--live"):
        return

    def blocked(*args, **kwargs):
        raise AssertionError("A test tried to use the network")

    monkeypatch.setattr(requests.Session, "request", blocked)


@pytest.fixture(autouse=True)
def test_friendly_settings(request, settings):
    """Tests use plain HTTP, whatever DEBUG is where they run."""
    settings.SECURE_SSL_REDIRECT = False
    # A laptop's .env may hold a real key. Only a live test gets to see it.
    if not request.node.get_closest_marker("live"):
        settings.PRICE_TRACKER_API_KEY = ""
    # The real storage needs collectstatic to have run (admin pages use it).
    settings.STORAGES = settings.STORAGES | {
        "staticfiles": {
            "BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"
        }
    }


@pytest.fixture
def fake_tcgdex(monkeypatch):
    fake = FakeTCGdex()
    monkeypatch.setattr(tcgdex.requests, "get", fake.get)
    return fake
