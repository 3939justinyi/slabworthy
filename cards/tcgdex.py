"""Everything that talks to the TCGdex API. Nothing here touches the database."""

import logging
import time
from decimal import Decimal
from urllib.parse import quote

import requests
from django.core.cache import cache

from .models import Variant

logger = logging.getLogger(__name__)

BASE_URL = "https://api.tcgdex.net/v2/en"
TIMEOUT_SECONDS = 10
MAX_RESULTS = 20
ATTEMPTS = 4  # for commands, which can afford to wait
SET_CACHE_SECONDS = 24 * 60 * 60
POCKET_SERIES = "tcgp"  # Pokémon TCG Pocket: digital cards nobody can grade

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
        # The user sees a friendly message, so record the real reason here.
        logger.error("TCGdex request for %s failed: %s", path, error)
        raise TCGdexError(path) from error


# TCGdex's filters have quirks that the search code works around. They were found
# by trying the real API, and "pytest --live" checks that they still behave this
# way.
#
# 1. "eq:" with one all-digit value, such as localId=eq:4, returns nothing.
#    With two or more values joined by "|" it matches exactly, so a value with
#    no other spelling is sent twice: eq:136|136.
# 2. "eq:" is case-sensitive, so tg05 alone would miss TG05.
# 3. To exclude several sets, "neq:" must be repeated once per set
#    (set.id=neq:A1&set.id=neq:A2). Joined with "|" it excludes nothing.


def number_filter(number):
    """An exact-match filter that treats 4, 04 and 004 as the same number."""
    number = number.replace("|", "")
    if number.isdigit():
        bare = number.lstrip("0") or "0"
        forms = list(dict.fromkeys([bare, bare.zfill(2), bare.zfill(3)]))
    else:
        forms = list(dict.fromkeys([number, number.upper(), number.lower()]))
    if len(forms) == 1:
        forms = forms * 2
    return "eq:" + "|".join(forms)


def sets_by_id():
    """{set ID: the set's summary}, cached for a day so new sets appear."""
    return cache.get_or_set(
        "tcgdex:sets",
        lambda: {s["id"]: s for s in _get("sets")},
        SET_CACHE_SECONDS,
    )


def get_set(set_id):
    """One set's full record, with its cards and set code, cached for a day."""
    return cache.get_or_set(
        f"tcgdex:set:{set_id}",
        lambda: _get(f"sets/{quote(set_id, safe='')}"),
        SET_CACHE_SECONDS,
    )


def _pocket_set_ids():
    """IDs of the Pocket sets, cached for a day like the set names."""
    return cache.get_or_set(
        "tcgdex:pocket-set-ids",
        lambda: [s["id"] for s in _get(f"series/{POCKET_SERIES}")["sets"]],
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
    # Excluded by TCGdex itself, so a page of results is never left short.
    # requests sends a list as the same parameter repeated.
    params["set.id"] = _not_pocket()
    params["pagination:page"] = 1
    params["pagination:itemsPerPage"] = MAX_RESULTS
    return _search_results(_get("cards", params))


def cards_with_number(number):
    """Every card with this number, in one search with no limit on results."""
    params = {"localId": number_filter(number), "set.id": _not_pocket()}
    return _search_results(_get("cards", params))


def _not_pocket():
    return [f"neq:{set_id}" for set_id in _pocket_set_ids()]


def _search_results(cards):
    sets = sets_by_id() if cards else {}
    results = []
    for card in cards:
        # Search results carry no set, but a card ID is "<set ID>-<number>".
        set_id = card["id"].removesuffix(f"-{card['localId']}")
        results.append(
            {
                "id": card["id"],
                "name": card["name"],
                "number": card["localId"],
                "set_id": set_id,
                "set_name": sets.get(set_id, {}).get("name", set_id),
                "image": card.get("image", ""),
            }
        )
    return results


def get_card(tcgdex_id):
    """The full TCGdex record for one card, including its prices."""
    if tcgdex_id in {".", ".."}:
        raise CardNotFound(tcgdex_id)
    card = _get(f"cards/{quote(tcgdex_id, safe='')}")
    # Search hides Pocket cards; this also stops one being added by its URL.
    if card["set"]["id"] in _pocket_set_ids():
        raise CardNotFound(tcgdex_id)
    return card


def get_card_with_retries(tcgdex_id):
    """get_card, tried again after a wait because TCGdex sometimes answers 503."""
    for attempt in range(1, ATTEMPTS + 1):
        try:
            return get_card(tcgdex_id)
        except CardNotFound:
            raise  # asking again won't help
        except TCGdexError:
            if attempt == ATTEMPTS:
                raise
            time.sleep(2 * attempt)


def available_variants(card_data):
    flags = card_data.get("variants") or {}
    return [variant for variant in Variant if flags.get(variant.value)]


def market_price(card_data, variant):
    """TCGplayer's market price in USD, or None. Low and mid are never used."""
    prices = (card_data.get("pricing") or {}).get("tcgplayer") or {}
    for key in PRICE_KEYS[variant]:
        price = (prices.get(key) or {}).get("marketPrice")
        if price is not None:
            return _usd(price)
    # TCGdex sometimes calls a card one variant and files its price under
    # another. With one of each, there's no doubt whose price it is.
    if available_variants(card_data) == [variant]:
        # Besides the prices there are strings, such as "unit".
        found = [
            price["marketPrice"]
            for price in prices.values()
            if isinstance(price, dict) and price.get("marketPrice") is not None
        ]
        if len(found) == 1:
            return _usd(found[0])
    return None


def tcgplayer_id(card_data, variant):
    """TCGplayer's product ID, from beside the variant's price, or None."""
    prices = (card_data.get("pricing") or {}).get("tcgplayer") or {}
    for key in PRICE_KEYS[variant]:
        product = (prices.get(key) or {}).get("productId")
        if product is not None:
            return product
    # As in market_price: a card with one variant may file it under another name.
    if available_variants(card_data) == [variant]:
        found = {
            price["productId"]
            for price in prices.values()
            if isinstance(price, dict) and price.get("productId") is not None
        }
        if len(found) == 1:
            return found.pop()
    return None


def _usd(price):
    return Decimal(str(price)).quantize(Decimal("0.01"))
