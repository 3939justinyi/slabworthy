from decimal import Decimal

import pytest
import requests
from django.core.cache import cache

from cards import tcgdex
from cards.models import Variant


@pytest.mark.parametrize("typed", ["4", "04", "004"])
def test_padded_and_unpadded_numbers_search_the_same(fake_tcgdex, typed):
    tcgdex.search_cards(number=typed)

    params = dict(fake_tcgdex.calls)["cards"]
    assert params["localId"] == "eq:4|04|004"


@pytest.mark.parametrize(
    "typed, expected",
    [
        ("136", "eq:136|136"),  # a lone value is sent twice
        ("tg05", "eq:tg05|TG05"),
        ("TG05", "eq:TG05|tg05"),
    ],
)
def test_number_filter_for_other_numbers(typed, expected):
    assert tcgdex.number_filter(typed) == expected


def test_search_is_capped_and_adds_set_names(fake_tcgdex):
    fake_tcgdex.responses["cards"] = [
        {"id": "sv01-001", "localId": "001", "name": "Pineco"}
    ]

    results = tcgdex.search_cards(name="pine", set_name="violet")

    params = dict(fake_tcgdex.calls)["cards"]
    assert params["name"] == "pine"
    assert params["set.name"] == "violet"
    assert params["pagination:itemsPerPage"] == 20
    assert results[0]["set_name"] == "Scarlet & Violet"
    assert results[0]["number"] == "001"


def test_empty_search_makes_no_request(fake_tcgdex):
    assert tcgdex.search_cards() == []
    assert fake_tcgdex.calls == []


def test_set_list_is_cached_for_a_day(fake_tcgdex, monkeypatch):
    fake_tcgdex.responses["cards"] = [
        {"id": "sv01-001", "localId": "001", "name": "Pineco"}
    ]
    timeouts = []
    real_add = cache.add

    def recording_add(key, value, timeout, **kwargs):
        timeouts.append(timeout)
        return real_add(key, value, timeout, **kwargs)

    # get_or_set stores new values with cache.add.
    monkeypatch.setattr(cache, "add", recording_add)

    tcgdex.search_cards(name="pine")
    tcgdex.search_cards(name="pineco")

    assert [path for path, _ in fake_tcgdex.calls].count("sets") == 1
    # One for the set names and one for the Pocket set IDs, each stored once.
    assert timeouts == [24 * 60 * 60] * 2


def test_network_failure_becomes_tcgdex_error(fake_tcgdex):
    fake_tcgdex.error = requests.Timeout()

    with pytest.raises(tcgdex.TCGdexError):
        tcgdex.get_card("swsh3-136")


@pytest.mark.parametrize(
    "variant, prices, expected",
    [
        (Variant.NORMAL, {"normal": {"marketPrice": 0.26}}, "0.26"),
        (Variant.HOLO, {"unlimited-holofoil": {"marketPrice": 46.28}}, "46.28"),
        (Variant.FIRST_EDITION, {"1st-edition": {"marketPrice": 35.93}}, "35.93"),
        (Variant.FIRST_EDITION, {"holofoil": {"marketPrice": 961.06}}, None),
        (Variant.NORMAL, {"normal": {"lowPrice": 0.02, "midPrice": 0.3}}, None),
        (Variant.W_PROMO, {"normal": {"marketPrice": 1}}, None),
    ],
)
def test_market_price(variant, prices, expected):
    price = tcgdex.market_price({"pricing": {"tcgplayer": prices}}, variant)

    assert price == (Decimal(expected) if expected else None)


def card_record(prices, **variants):
    return {"variants": variants, "pricing": {"tcgplayer": {"unit": "USD", **prices}}}


def test_the_only_price_of_a_one_variant_card_is_used():
    # As TCGdex has 30th-058: a normal card, priced under holofoil.
    card = card_record({"holofoil": {"marketPrice": 0.23}}, normal=True, holo=False)

    assert tcgdex.market_price(card, Variant.NORMAL) == Decimal("0.23")
    # Not a variant the card comes in.
    assert tcgdex.market_price(card, Variant.REVERSE) is None


@pytest.mark.parametrize(
    "prices, variants",
    [
        # Two variants: the one price could belong to the other.
        ({"holofoil": {"marketPrice": 0.23}}, {"normal": True, "holo": True}),
        # Two prices: no telling which is right.
        (
            {"holofoil": {"marketPrice": 1}, "reverse-holofoil": {"marketPrice": 2}},
            {"normal": True},
        ),
        # A price with no market figure is no price.
        ({"holofoil": {"lowPrice": 0.01}}, {"normal": True}),
    ],
)
def test_a_price_is_not_borrowed_when_in_doubt(prices, variants):
    card = card_record(prices, **variants)

    assert tcgdex.market_price(card, Variant.NORMAL) is None


def test_search_excludes_every_pocket_set(fake_tcgdex):
    tcgdex.search_cards(name="pikachu")

    params = dict(fake_tcgdex.calls)["cards"]
    assert params["set.id"] == ["neq:A1", "neq:P-A"]


def test_pocket_card_cannot_be_fetched(fake_tcgdex):
    fake_tcgdex.responses["cards/A1-001"] = {"id": "A1-001", "set": {"id": "A1"}}

    with pytest.raises(tcgdex.CardNotFound):
        tcgdex.get_card("A1-001")


def test_failures_are_logged(fake_tcgdex, caplog):
    fake_tcgdex.error = requests.Timeout("timed out")

    with pytest.raises(tcgdex.TCGdexError):
        tcgdex.get_card("swsh3-136")

    assert "cards/swsh3-136 failed: timed out" in caplog.text
