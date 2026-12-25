import copy
import json

import httpx2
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


# What a Claude reply says was read, unless a test changes it.
READING = {
    "is_pokemon_card": True,
    "in_english": True,
    "name": "Furret",
    "number": "136",
    "set_size": "189",
    "set_code": "DAA",
    "stamp": "",
}


class FakeClaude:
    """Stands in for the network under the anthropic package.

    Its own code still builds the request and reads the reply. Tests change the
    attributes to set up a case.
    """

    def __init__(self):
        self.reading = dict(READING)
        self.stop_reason = "end_turn"
        self.text = None  # sent instead of the reading
        self.status = 200
        self.error_body = None  # the "error" part of a failed reply
        self.raises = None  # an httpx2 exception class
        self.requests = []

    @property
    def sent(self):
        """The body of the only request."""
        (request,) = self.requests
        return json.loads(request.content)

    def handle(self, transport, request):
        request.read()
        self.requests.append(request)
        if self.raises:
            raise self.raises("fake", request=request)
        if self.status != 200:
            body = {"type": "error", "error": self.error_body}
            return httpx2.Response(self.status, json=body, request=request)
        text = json.dumps(self.reading) if self.text is None else self.text
        body = {
            "id": "msg_fake",
            "type": "message",
            "role": "assistant",
            "model": json.loads(request.content)["model"],
            "content": [{"type": "text", "text": text}],
            "stop_reason": self.stop_reason,
            "stop_sequence": None,
            "usage": {"input_tokens": 5000, "output_tokens": 100},
        }
        return httpx2.Response(200, json=body, request=request)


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
            # The reprint sets, which naming a card from a photo looks in.
            "sets/cel25cc": {"name": "Celebrations Classic Collection", "cards": []},
            "sets/30th-c": {"name": "30th Classic Collection", "cards": []},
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

    # The anthropic package uses httpx2. It turns any Exception from the network
    # into an ordinary connection error, so this has to fail in a way it can't
    # catch.
    def blocked_httpx(*args, **kwargs):
        pytest.fail("A test tried to use the network")

    monkeypatch.setattr(httpx2.HTTPTransport, "handle_request", blocked_httpx)
    monkeypatch.setattr(
        httpx2.AsyncHTTPTransport, "handle_async_request", blocked_httpx
    )


@pytest.fixture(autouse=True)
def test_friendly_settings(request, settings):
    """Tests use plain HTTP, whatever DEBUG is where they run."""
    settings.SECURE_SSL_REDIRECT = False
    # A laptop's .env may hold real keys. Only a live test gets to see them.
    if not request.node.get_closest_marker("live"):
        settings.PRICE_TRACKER_API_KEY = ""
        settings.CARD_ID_API_KEY = ""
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


@pytest.fixture
def fake_claude(monkeypatch, settings):
    fake = FakeClaude()
    settings.CARD_ID_API_KEY = "test-card-key"
    monkeypatch.setattr(
        httpx2.HTTPTransport,
        "handle_request",
        lambda transport, request: fake.handle(transport, request),
    )
    return fake
