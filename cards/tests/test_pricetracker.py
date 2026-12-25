"""Graded prices: reading the API, spending credits and showing the result."""

import copy
import datetime
import uuid
from decimal import Decimal

import pytest
import requests
from django.urls import reverse
from django.utils import timezone

from cards import pricetracker, tcgdex
from cards.models import (
    Card,
    CenteringStandard,
    CollectionItem,
    GradedPrice,
    GradedPriceLookup,
)

from .conftest import FURRET, FakeResponse
from .test_centering_page import upload
from .test_grading import borders, centred, saved_check  # noqa: F401 (a fixture)

pytestmark = pytest.mark.django_db

KEY = "test-key-123"


def grade(smart, count=10, median=None):
    return {
        "count": count,
        "medianPrice": median,
        "smartMarketPrice": {"price": smart},
    }


def record(primary, by_grade, *, printings=None, outliers=(), others=None):
    """The parts of an API record the app reads, shaped like the real ones."""
    ebay = {
        "salesByGrade": by_grade,
        "smartPriceOutlierByGrade": {key: key in outliers for key in by_grade},
    }
    if others:
        ebay["salesByPrinting"] = others
    return {
        "tcgPlayerId": "219333",
        "printingsAvailable": printings or [primary],
        "prices": {"primaryPrinting": primary},
        "ebay": ebay,
    }


# Like Neo Genesis Lugia: one product, and the main figures are 1st Edition.
LUGIA = record(
    "1st Edition Holofoil",
    {"psa9": grade(13500)},
    printings=["Unlimited Holofoil", "1st Edition Holofoil"],
    others={
        "Unlimited Holofoil": {
            "salesByGrade": {"psa9": grade(2400, 20, median=2880)},
            "smartPriceOutlierByGrade": {"psa9": False},
        }
    },
)

# Furret: normal and reverse holo share a product.
FURRET_RECORD = record(
    "Normal",
    {"psa10": grade(40.5, 12), "psa9": grade(15, 2), "bgs9_5": grade(30)},
    printings=["Normal", "Reverse Holofoil"],
    others={
        "Reverse Holofoil": {
            "salesByGrade": {"psa10": grade(55, 4)},
            "smartPriceOutlierByGrade": {"psa10": False},
        }
    },
)


def prices(rec, variant, **kwargs):
    """{(company, grade): (price, sales)} as the parser reads them."""
    found = pricetracker.graded_prices(
        rec, variant, list(CenteringStandard.objects.all()), **kwargs
    )
    return {
        (p["company"], float(p["grade"])): (float(p["price_usd"]), p["sales"])
        for p in found
    }


# Reading a record.


def test_only_the_grades_with_standards_are_kept():
    by_grade = {
        key: grade(100) for key in ["psa10", "psa6", "cgc10", "bgs10", "tag8_5"]
    }

    found = prices(record("Holofoil", by_grade), "holo")

    assert set(found) == {("PSA", 10.0), ("TAG", 8.5)}


def test_an_outlier_takes_the_median():
    by_grade = {"psa10": grade(900, median=500), "psa9": grade(200, median=150)}

    found = prices(record("Holofoil", by_grade, outliers=["psa10"]), "holo")

    assert found == {("PSA", 10.0): (500, 10), ("PSA", 9.0): (200, 10)}


def test_a_grade_with_no_sales_or_no_price_is_left_out():
    by_grade = {"psa10": grade(100, count=0), "psa9": grade(None)}

    assert prices(record("Holofoil", by_grade), "holo") == {}


def test_a_holo_is_not_priced_as_a_first_edition():
    assert prices(LUGIA, "holo") == {("PSA", 9.0): (2400, 20)}


def test_a_first_edition_is_only_read_from_sales_by_printing():
    # The main figures are 1st Edition here, but they aren't listed by printing.
    assert prices(LUGIA, "firstEdition") == {}

    unlimited_first = record(
        "Unlimited Holofoil",
        {"psa9": grade(100)},
        others={"1st Edition Holofoil": {"salesByGrade": {"psa9": grade(900)}}},
    )
    assert prices(unlimited_first, "firstEdition") == {("PSA", 9.0): (900, 10)}


def test_a_reverse_holo_gets_only_reverse_holo_sales():
    assert prices(FURRET_RECORD, "reverse") == {("PSA", 10.0): (55, 4)}
    assert prices(FURRET_RECORD, "normal")[("PSA", 10.0)] == (40.5, 12)


@pytest.mark.parametrize("primary", ["Normal", "Reverse Holofoil"])
def test_a_reverse_holo_never_borrows_the_main_figures(primary):
    assert prices(record(primary, {"psa10": grade(100)}), "reverse") == {}


def test_a_holo_is_not_priced_as_a_normal_when_both_are_printed():
    assert prices(record("Normal", {"psa10": grade(100)}), "holo") == {}


def test_a_cards_only_printing_counts_whatever_tcgplayer_calls_it():
    found = prices(record("Normal", {"psa10": grade(100)}), "holo", only_variant=True)

    assert found == {("PSA", 10.0): (100, 10)}


def test_no_record_means_no_prices():
    assert prices(None, "holo") == {}


def test_the_product_id_comes_from_beside_the_variants_price():
    card = copy.deepcopy(FURRET)
    card["pricing"]["tcgplayer"]["normal"]["productId"] = 1
    card["pricing"]["tcgplayer"]["reverse-holofoil"]["productId"] = 2

    assert tcgdex.tcgplayer_id(card, "normal") == 1
    assert tcgdex.tcgplayer_id(card, "reverse") == 2
    assert tcgdex.tcgplayer_id(card, "firstEdition") is None


# Calling the API.


class FakeTracker:
    """Stands in for the API. Tests change .record, .status or .error."""

    def __init__(self):
        self.record = FURRET_RECORD
        self.status = 200
        self.headers = {}
        self.error = None
        self.calls = []

    def get(self, params, headers, timeout):
        assert timeout, "every request needs a timeout"
        assert headers == {"Authorization": f"Bearer {KEY}"}
        assert params["includeEbay"] == "true"
        self.calls.append(params["tcgPlayerId"])
        if self.error:
            raise self.error
        response = FakeResponse({"data": self.record}, self.status)
        response.headers = self.headers
        return response


@pytest.fixture
def tracker(monkeypatch, settings, fake_tcgdex):
    """A fake API with a key set. TCGdex is faked too."""
    settings.PRICE_TRACKER_API_KEY = KEY
    furret = fake_tcgdex.responses["cards/swsh3-136"]
    for price in ("normal", "reverse-holofoil"):
        furret["pricing"]["tcgplayer"][price]["productId"] = 219333
    fake = FakeTracker()

    def get(url, params=None, headers=None, timeout=None):
        if url == pricetracker.URL:
            return fake.get(params, headers, timeout)
        return fake_tcgdex.get(url, params=params, timeout=timeout)

    monkeypatch.setattr(requests, "get", get)
    return fake


def test_an_unknown_card_is_nothing_found(tracker):
    tracker.status = 404

    assert pricetracker.lookup(1) is None


@pytest.mark.parametrize("data", [None, []])
def test_an_empty_answer_is_nothing_found(tracker, data):
    tracker.record = data

    assert pricetracker.lookup(1) is None


@pytest.mark.parametrize(
    "remaining, out", [("0", True), ("1", True), (None, True), ("50", False)]
)
def test_only_a_spent_day_counts_as_out_of_credits(tracker, remaining, out):
    tracker.status = 429
    tracker.headers = {"X-RateLimit-Daily-Remaining": remaining} if remaining else {}

    with pytest.raises(pricetracker.PriceTrackerError) as raised:
        pricetracker.lookup(1)

    assert isinstance(raised.value, pricetracker.OutOfCredits) is out


@pytest.mark.parametrize(
    "error",
    [requests.ConnectionError("down"), requests.exceptions.InvalidHeader(KEY)],
)
def test_a_failure_never_logs_the_key(tracker, caplog, error):
    tracker.error = error

    with pytest.raises(pricetracker.PriceTrackerError) as raised:
        pricetracker.lookup(1)

    assert KEY not in caplog.text
    assert raised.value.__suppress_context__


def test_without_a_key_nothing_is_sent(settings):
    with pytest.raises(pricetracker.NotSetUp):
        pricetracker.lookup(1)


# The button.


@pytest.fixture
def user(client, django_user_model):
    user = django_user_model.objects.create_user(username="ash")
    client.force_login(user)
    return user


def furret_item(user, variant="normal"):
    card, _ = Card.objects.get_or_create(
        tcgdex_id="swsh3-136",
        defaults={"name": "Furret", "set_id": "swsh3", "number": "136",
                  "supertype": "Pokemon"},
    )
    return CollectionItem.objects.create(user=user, card=card, variant=variant)


@pytest.fixture
def item(user):
    return furret_item(user)


def tap(client, item, check=None):
    """Press "Show graded prices" on a check, a well centred one by default."""
    check = check or saved_check(item, front=borders(), back=borders())
    url = reverse("graded_prices", args=[item.pk])
    response = client.post(url, {"visit": str(check.visit)})
    assert response.status_code == 200
    return " ".join(response.content.decode().split())


def age_the_lookup(days):
    then = timezone.localdate() - datetime.timedelta(days=days)
    GradedPriceLookup.objects.update(date=then)
    GradedPrice.objects.update(date=then)


def test_prices_are_shown_at_the_grade_and_the_next_one_down(client, item, tracker):
    page = tap(client, item)

    today = timezone.localdate()
    dated = f"as of {today:%b} {today.day}, {today.year}"
    assert f"PSA 10: <strong>$40.50</strong> <small> from 12 sales, {dated}" in page
    assert "PSA 9: <strong>$15.00</strong> <small> from 2 sales" in page
    assert page.count("Fewer than 3 sales") == 1
    assert "PSA 8" not in page
    assert "Beckett 9.5: <strong>$30.00</strong>" in page
    assert "Beckett 9: no sales found" in page
    assert "TAG 10: no sales found" in page
    assert "TAG 9: no sales found" in page


def test_the_next_grade_down_follows_the_cards_grade(client, item, tracker):
    off = saved_check(item, front=borders(57), back=borders())

    page = tap(client, item, off)

    assert "PSA 9:" in page and "PSA 8:" in page and "PSA 10:" not in page


def test_nothing_is_looked_up_until_the_button_is_tapped(client, item, tracker):
    check = saved_check(item, front=borders(), back=borders())

    page = client.get(reverse("item", args=[item.pk])).content.decode()

    assert "Show graded prices" in page
    assert str(check.visit) in page
    assert tracker.calls == []


def test_the_button_appears_once_both_sides_are_in(client, item, tracker, centred):
    visit = uuid.uuid4()

    first = upload(client, item, "front", centred, visit).content.decode()
    second = upload(client, item, "back", centred, visit).content.decode()

    assert "Show graded prices" not in first
    assert "Show graded prices" in second
    assert tracker.calls == []


def test_without_a_key_the_page_says_prices_are_not_set_up(client, item):
    check = saved_check(item, front=borders(), back=borders())

    page = client.get(reverse("item", args=[item.pk])).content.decode()

    assert "Graded prices aren&#x27;t set up." in page or "aren't set up" in page
    assert "Show graded prices" not in page
    assert "aren&#x27;t set up" in tap(client, item, check)


def test_prices_are_reused_for_a_week(client, item, tracker):
    tap(client, item)
    age_the_lookup(6)

    assert "$40.50" in tap(client, item)
    assert tracker.calls == [219333]

    age_the_lookup(7)
    tap(client, item)
    assert tracker.calls == [219333, 219333]


def test_a_lookup_that_found_nothing_is_remembered(client, item, tracker):
    tracker.record = None

    assert "no sales found" in tap(client, item)
    tap(client, item)

    assert tracker.calls == [219333]
    assert not GradedPrice.objects.exists()


def test_one_lookup_covers_the_variants_that_share_a_product(client, user, tracker):
    tap(client, furret_item(user, "normal"))

    page = tap(client, furret_item(user, "reverse"))

    assert "PSA 10: <strong>$55.00</strong>" in page
    assert "$40.50" not in page
    assert tracker.calls == [219333]


def test_a_demo_account_never_looks_prices_up(client, django_user_model, tracker):
    demo = django_user_model.objects.create_user(username="demo:abc")
    client.force_login(demo)
    item = furret_item(demo)

    assert "The demo doesn&#x27;t look up graded prices" in tap(client, item)
    assert tracker.calls == []


def test_a_demo_account_sees_prices_someone_else_looked_up(
    client, user, django_user_model, tracker
):
    tap(client, furret_item(user))
    demo = django_user_model.objects.create_user(username="demo:abc")
    client.force_login(demo)

    assert "$40.50" in tap(client, furret_item(demo))
    assert tracker.calls == [219333]


def test_when_the_days_credits_run_out_it_says_so(client, item, tracker):
    tracker.status = 429

    assert "Try again tomorrow." in tap(client, item)
    assert not GradedPriceLookup.objects.exists()


def test_a_failed_lookup_is_not_remembered(client, item, tracker):
    tracker.status = 500
    assert "Couldn&#x27;t get graded prices" in tap(client, item)

    tracker.status = 200
    assert "$40.50" in tap(client, item)


def test_tcgdex_being_down_spends_nothing(client, item, tracker, fake_tcgdex):
    fake_tcgdex.error = requests.ConnectionError("down")

    assert "Couldn&#x27;t get graded prices" in tap(client, item)
    assert tracker.calls == []


def test_a_card_with_no_product_id_spends_nothing(client, user, tracker):
    item = furret_item(user, "firstEdition")

    assert "no sales found" in tap(client, item)
    assert tracker.calls == []


def test_a_card_under_every_lowest_grade_spends_nothing(client, item, tracker):
    bad = saved_check(item, front=borders(90), back=borders(99))

    page = tap(client, item, bad)

    assert page.count("below the lowest grade checked here") == 3
    assert tracker.calls == []


def test_the_button_needs_both_sides(client, item, tracker):
    check = saved_check(item, front=borders())
    url = reverse("graded_prices", args=[item.pk])

    assert client.post(url, {"visit": str(check.visit)}).status_code == 404
    assert client.get(url).status_code == 405
    assert tracker.calls == []


def test_another_users_card_is_not_found(client, user, django_user_model, tracker):
    other = furret_item(django_user_model.objects.create_user(username="gary"))
    check = saved_check(other, front=borders(), back=borders())
    url = reverse("graded_prices", args=[other.pk])

    assert client.post(url, {"visit": str(check.visit)}).status_code == 404
    assert tracker.calls == []


def test_an_evening_check_shows_that_days_date(client, item):
    check = saved_check(item, front=borders(), back=borders())
    evening = datetime.datetime(2026, 12, 25, 1, 30, tzinfo=datetime.UTC)
    type(check).objects.update(checked_at=evening)  # 8:30 pm on the 24th

    page = client.get(reverse("item", args=[item.pk])).content.decode()

    assert "Dec 24, 2026" in page


def test_prices_are_stored_as_money(client, item, tracker):
    tap(client, item)

    saved = GradedPrice.objects.get(company="PSA", grade=10, variant="normal")
    assert (saved.price_usd, saved.sales) == (Decimal("40.50"), 12)
    assert saved.date == timezone.localdate()
