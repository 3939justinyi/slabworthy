"""Everything that talks to the TCGdex API. Nothing here touches the database."""

from decimal import Decimal
from urllib.parse import quote

import requests
from django.core.cache import cache

from .models import Variant

BASE_URL = "https://api.tcgdex.net/v2/en"
TIMEOUT_SECONDS = 10
MAX_RESULTS = 20
SET_CACHE_SECONDS = 24 * 60 * 60

# TCGdex's TCGplayer price keys for each variant. Older sets name them
# differently from newer ones. A 1st Edition card never borrows an unlimited
# price, and TCGplayer has no key for W Promo.
PRICE_KEYS = {
    Variant.NORMAL: ["normal", "unlimited"],
    Variant.HOLO: ["holofoil", "unlimited-holofoil"],
    Variant.REVERSE: ["reverse-holofoil"],
    Variant.FIRST_EDITION: ["1st-edition", "1st-edition-holofoil"],
    Variant.W_PROMO: [],
}


class TCGdexError(Exception):
    """TCGdex couldn't be reached or sent something unusable."""


class CardNotFound(TCGdexError):
    pass


def _get(path, params=None):
    try:
        response = requests.get(
            f"{BASE_URL}/{path}", params=params, timeout=TIMEOUT_SECONDS
        )
        if response.status_code == 404:
            raise CardNotFound(path)
        response.raise_for_status()
        return response.json()
    except requests.RequestException as error:
        raise TCGdexError(path) from error


def number_filter(number):
    """An exact-match filter that treats 4, 04 and 004 as the same number."""
    number = number.replace("|", "")
    if number.isdigit():
        bare = number.lstrip("0") or "0"
        forms = list(dict.fromkeys([bare, bare.zfill(2), bare.zfill(3)]))
    else:
        # "eq:" is case-sensitive, so tg05 must also be sent as TG05.
        forms = list(dict.fromkeys([number, number.upper(), number.lower()]))
    # TCGdex returns nothing for a single number after "eq:", but matches
    # correctly when given two or more values, so a lone value is repeated.
    if len(forms) == 1:
        forms = forms * 2
    return "eq:" + "|".join(forms)


def _set_names():
    """{set ID: set name}, cached for a day so new sets appear on their own."""
    return cache.get_or_set(
        "tcgdex:set-names",
        lambda: {s["id"]: s["name"] for s in _get("sets")},
        SET_CACHE_SECONDS,
    )


def search_cards(name="", set_name="", number=""):
    """Up to MAX_RESULTS cards matching every field that was filled in."""
    params = {}
    if name:
        params["name"] = name
    if set_name:
        params["set.name"] = set_name
    if number:
        params["localId"] = number_filter(number)
    if not params:
        return []
    params["pagination:page"] = 1
    params["pagination:itemsPerPage"] = MAX_RESULTS

    cards = _get("cards", params)
    set_names = _set_names() if cards else {}

    results = []
    for card in cards:
        # Search results carry no set, but a card ID is "<set ID>-<number>".
        set_id = card["id"].removesuffix(f"-{card['localId']}")
        results.append(
            {
                "id": card["id"],
                "name": card["name"],
                "number": card["localId"],
                "set_name": set_names.get(set_id, set_id),
                "image": card.get("image", ""),
            }
        )
    return results


def get_card(tcgdex_id):
    """The full TCGdex record for one card, including its prices."""
    if tcgdex_id in {".", ".."}:
        raise CardNotFound(tcgdex_id)
    return _get(f"cards/{quote(tcgdex_id, safe='')}")


def available_variants(card_data):
    flags = card_data.get("variants") or {}
    return [variant for variant in Variant if flags.get(variant.value)]


def market_price(card_data, variant):
    """TCGplayer's market price in USD, or None. Low and mid are never used."""
    prices = (card_data.get("pricing") or {}).get("tcgplayer") or {}
    for key in PRICE_KEYS[variant]:
        price = (prices.get(key) or {}).get("marketPrice")
        if price is not None:
            return Decimal(str(price)).quantize(Decimal("0.01"))
    return None
