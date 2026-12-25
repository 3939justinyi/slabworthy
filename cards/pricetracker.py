"""Everything that calls the Pokémon Price Tracker API, for graded prices.

Nothing here touches the database. A lookup costs 2 of the day's 100 credits, so
cards/graded.py decides when one is worth making.
"""

import logging
from decimal import Decimal

import requests
from django.conf import settings

from .models import GradingCompany, Variant

logger = logging.getLogger(__name__)

URL = "https://www.pokemonpricetracker.com/api/v2/cards"
TIMEOUT_SECONDS = 20
CREDITS_PER_LOOKUP = 2

# How the API spells each company in a grade's key, such as bgs9_5.
COMPANY_KEYS = {
    GradingCompany.PSA: "psa",
    GradingCompany.BECKETT: "bgs",
    GradingCompany.TAG: "tag",
}

# The API's names for each variant's printing. W Promo has none.
PRINTINGS = {
    Variant.NORMAL: ["Normal", "Unlimited"],
    Variant.HOLO: ["Holofoil", "Unlimited Holofoil"],
    Variant.REVERSE: ["Reverse Holofoil"],
    Variant.FIRST_EDITION: ["1st Edition", "1st Edition Holofoil"],
    Variant.W_PROMO: [],
}


class PriceTrackerError(Exception):
    """The API couldn't be reached or sent something unusable."""


class NotSetUp(PriceTrackerError):
    """There's no API key."""


class OutOfCredits(PriceTrackerError):
    """The day's credits are used up."""


def is_set_up():
    return bool(settings.PRICE_TRACKER_API_KEY)


def lookup(tcgplayer_id):
    """The API's record for one TCGplayer product, or None if it has none."""
    if not is_set_up():
        raise NotSetUp
    try:
        response = requests.get(
            URL,
            params={"tcgPlayerId": tcgplayer_id, "includeEbay": "true"},
            headers={"Authorization": f"Bearer {settings.PRICE_TRACKER_API_KEY}"},
            timeout=TIMEOUT_SECONDS,
        )
        if response.status_code == 404:
            return None
        if response.status_code == 429:
            # Also sent for too many calls in a minute, with credits to spare.
            left = response.headers.get("X-RateLimit-Daily-Remaining", "")
            if left.isdigit() and int(left) >= CREDITS_PER_LOOKUP:
                raise PriceTrackerError("too many lookups in a minute")
            raise OutOfCredits
        response.raise_for_status()
        return response.json()["data"] or None
    except (requests.RequestException, KeyError) as error:
        # Only the kind of error: some messages quote the header with the key.
        # "from None" keeps it out of tracebacks too.
        logger.error(
            "Price tracker lookup for %s failed: %s",
            tcgplayer_id,
            type(error).__name__,
        )
        raise PriceTrackerError(tcgplayer_id) from None


def graded_prices(record, variant, standards, *, only_variant=False):
    """This variant's price and number of sales at each grade in standards.

    record is what lookup() returned. only_variant says the card is printed no
    other way. A grade with no sales is left out.
    """
    sales = _sales_of_printing(record or {}, variant, only_variant)
    by_grade = sales.get("salesByGrade") or {}
    outliers = sales.get("smartPriceOutlierByGrade") or {}
    found = []
    for standard in standards:
        key = f"{COMPANY_KEYS[standard.company]}{standard.grade.normalize():f}"
        key = key.replace(".", "_")
        grade = by_grade.get(key) or {}
        price = _price(grade, outliers.get(key))
        if price is None or not grade.get("count"):
            continue
        found.append(
            {
                "company": standard.company,
                "grade": standard.grade,
                "price_usd": Decimal(str(price)).quantize(Decimal("0.01")),
                "sales": grade["count"],
            }
        )
    return found


def _price(grade, outlier):
    """The API's smart price for a grade, or the median where that is doubtful.

    It's doubtful if the API flags it as an outlier or has low confidence in it,
    or if it's outside the range of the sales themselves.
    """
    smart = grade.get("smartMarketPrice") or {}
    price = smart.get("price")
    doubtful = outlier or smart.get("confidence") == "low"
    if price is not None:
        low, high = grade.get("minPrice"), grade.get("maxPrice")
        doubtful = doubtful or (low is not None and price < low)
        doubtful = doubtful or (high is not None and price > high)
    return grade.get("medianPrice") if doubtful else price


def _sales_of_printing(record, variant, only_variant):
    """The part of a record holding this printing's graded sales, or {}.

    The main figures in record["ebay"] are for one printing only, the "primary"
    one, which on many older cards is 1st Edition. The others are under
    salesByPrinting. The main figures are used only when the primary printing is
    the one asked for, and never for a reverse holo, because another printing's
    price would be wrong.
    """
    ebay = record.get("ebay") or {}
    names = PRINTINGS[variant]
    if variant != Variant.REVERSE:
        primary = (record.get("prices") or {}).get("primaryPrinting")
        # TCGdex may call a card's one printing holo where TCGplayer says
        # normal, or the other way round.
        same_one = (
            only_variant
            and variant in (Variant.NORMAL, Variant.HOLO)
            and primary in ("Normal", "Holofoil")
            and record.get("printingsAvailable") == [primary]
        )
        if primary in names or same_one:
            return ebay
    others = ebay.get("salesByPrinting") or {}
    for name in names:
        if name in others:
            return others[name]
    return {}
