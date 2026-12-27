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
    PriceSnapshot,
)

from .conftest import FURRET, FakeResponse
from .test_centering_page import upload
from .test_grading import borders, centred, saved_check  # noqa: F401 (a fixture)

pytestmark = pytest.mark.django_db

KEY = "test-key-123"


def grade(smart, count=10, median=None, *, confidence="high", low=None, high=None):
    return {
        "count": count,
        "medianPrice": median,
        "minPrice": low,
        "maxPrice": high,
        "smartMarketPrice": {"price": smart, "confidence": confidence},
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


@pytest.mark.parametrize(
    "grade_data, price",
    [
        (grade(900, median=500, confidence="low"), 500),
        (grade(900, median=500, confidence="medium"), 900),
        (grade(399, median=500, low=400, high=800), 500),
        (grade(801, median=500, low=400, high=800), 500),
        (grade(400, median=500, low=400, high=800), 400),
        (grade(800, median=500, low=400, high=800), 800),
    ],
)
def test_a_doubtful_smart_price_gives_way_to_the_median(grade_data, price):
    found = prices(record("Holofoil", {"psa10": grade_data}), "holo")

    assert found == {("PSA", 10.0): (price, 10)}


def test_a_first_edition_reads_the_main_figures_when_they_are_1st_edition():
    assert prices(LUGIA, "firstEdition") == {("PSA", 9.0): (13500, 10)}


def test_a_first_edition_is_otherwise_read_from_sales_by_printing():
    assert prices(record("Holofoil", {"psa9": grade(100)}), "firstEdition") == {}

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
        self.records = {}  # by product ID, where one test needs several cards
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
        data = self.records.get(params["tcgPlayerId"], self.record)
        response = FakeResponse({"data": data}, self.status)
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


def today_shown():
    today = timezone.localdate()
    return f"{today:%b} {today.day}, {today.year}"


def test_prices_are_shown_at_the_grade_and_the_next_one_down(client, item, tracker):
    page = tap(client, item)

    assert "PSA 10: $40.50 <small>from 12 sales</small>" in page
    assert "PSA 9: $15.00 <small>from 2 sales, fewer than 3" in page
    assert page.count("fewer than 3, so") == 1
    assert "PSA 8" not in page
    assert "Beckett 9.5: $30.00" in page
    assert "Beckett 9: no sales found" in page
    assert "TAG 10: no sales found" in page
    assert "TAG 9: no sales found" in page
    assert f"Graded prices from {today_shown()}" in page
    assert "It's an estimate" in page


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

    assert "PSA 10: $55.00" in page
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
    PriceSnapshot.objects.create(
        card=item.card, variant="normal", date=timezone.localdate(), price_usd=1
    )
    bad = saved_check(item, front=borders(90), back=borders(99))

    page = tap(client, item, bad)

    # Once for each company, and once in the answer panel.
    assert page.count("below the lowest grade checked here") == 4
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


# The grading answers on the page.


def raw_prices():
    return {(p.variant, str(p.price_usd), p.date) for p in PriceSnapshot.objects.all()}


def test_a_lookup_also_saves_todays_raw_prices(client, item, tracker):
    assert raw_prices() == set()

    page = tap(client, item)

    today = timezone.localdate()
    assert raw_prices() == {("normal", "0.26", today), ("reverse", "0.42", today)}
    assert f"Raw price $0.26, as of {today_shown()}." in page


def test_each_company_gets_an_answer_and_the_best_is_first(client, item, tracker):
    page = tap(client, item)

    # PSA and Beckett sell for less than grading costs. TAG has no prices, and
    # "Can't say" is listed last.
    assert "Beckett: Not worth it" in page
    assert "TAG: Can't say" not in page  # escaped in the HTML
    assert "TAG: Can&#x27;t say" in page
    assert "PSA: Can&#x27;t say" not in page
    assert "PSA: Not worth it" in page
    assert page.index("PSA:") < page.index("TAG:")


def test_a_card_that_isnt_near_mint_cant_be_judged(client, item, tracker):
    item.condition = "LP"
    item.save()

    page = tap(client, item)

    assert page.count("Can&#x27;t say") == 4  # each company, and the panel
    assert "isn&#x27;t marked Near Mint" in page
    assert "PSA 10: $40.50" in page
    assert "Gains" not in page and "Loses" not in page


def test_a_card_with_no_raw_price_cant_be_judged(client, item, tracker, fake_tcgdex):
    del fake_tcgdex.responses["cards/swsh3-136"]["pricing"]["tcgplayer"]["normal"][
        "marketPrice"
    ]

    page = tap(client, item)

    assert page.count("There&#x27;s no raw price") == 4
    assert "No raw price." in page


def tap_with(client, item, check, **numbers):
    url = reverse("graded_prices", args=[item.pk])
    data = {"visit": str(check.visit), "cards": 1, "shipping": 30,
            "selling_fee": "13.25"} | numbers
    response = client.post(url, data)
    assert response.status_code == 200
    return " ".join(response.content.decode().split())


def test_the_numbers_are_shown_with_their_defaults(client, item, tracker):
    page = tap(client, item)

    assert 'name="cards" value="1"' in page
    assert 'name="shipping" value="30"' in page
    assert 'name="selling_fee" value="13.25"' in page


def test_changing_the_numbers_redoes_the_sums_without_a_lookup(client, item, tracker):
    check = saved_check(item, front=borders(), back=borders())
    first = tap(client, item, check)

    page = tap_with(client, item, check, cards=10, shipping=50, selling_fee=0)

    # PSA 10: 40.50 - 0.26 raw, - 39.99 Value - 5 shipping.
    assert "Loses $4.75" in page and "Loses $4.75" not in first
    assert 'name="cards" value="10"' in page
    assert tracker.calls == [219333]


def test_numbers_that_make_no_sense_are_refused(client, item, tracker):
    check = saved_check(item, front=borders(), back=borders())

    page = tap_with(client, item, check, cards=0, selling_fee=101)

    assert "Cards in the order: " in page and "Selling fee (%): " in page
    assert "Check the numbers below." in page
    assert "$40.50" not in page and 'class="verdict"' not in page
    assert tracker.calls == []


# Charizard as it was on 2026-12-24, from the API and TCGdex to the page.


def charizard(client, user, tracker, fake_tcgdex, front):
    fake_tcgdex.responses["cards/base1-4"] = {
        "id": "base1-4",
        "set": {"id": "base1"},
        "variants": {"holo": True},
        "pricing": {
            "tcgplayer": {
                "holofoil": {"productId": 42382, "marketPrice": 1019.67}
            }
        },
    }
    tracker.record = record(
        "Holofoil",
        {
            "psa10": grade(7273.13, 43, 9900, confidence="low", low=8100, high=18000),
            "psa9": grade(3029.07, 247, 1890, low=850, high=4980),
            "psa8": grade(1198.2, 319, 850, low=396, high=2000),
        },
    )
    card = Card.objects.create(
        tcgdex_id="base1-4", name="Charizard", supertype="Pokemon"
    )
    item = CollectionItem.objects.create(user=user, card=card, variant="holo")
    check = saved_check(item, front=borders(front), back=borders())
    return tap(client, item, check)


def test_a_charizard_allowing_a_10_is_worth_grading(
    client, user, tracker, fake_tcgdex
):
    page = charizard(client, user, tracker, fake_tcgdex, front=50)

    assert "PSA: Worth it" in page
    assert "Premier service, $599.00 fee" in page
    assert "PSA 10: $9,900.00" in page
    assert "Gains $7,074.69" in page and "Gains $1,114.15" in page


def test_a_charizard_allowing_a_9_is_only_worth_it_at_a_9(
    client, user, tracker, fake_tcgdex
):
    page = charizard(client, user, tracker, fake_tcgdex, front=57)

    assert "PSA: Only if it gets a 9" in page
    assert "Super Express service, $349.00 fee" in page
    assert "Gains $1,364.15" in page and "Loses $224.13" in page


def test_a_missing_price_shows_what_it_would_take_to_break_even(client, item, tracker):
    page = tap(client, item)

    # TAG has no prices: 0.26 raw + (59.95 Standard + 30) / 0.8675.
    assert (
        "TAG 10: no sales found <br> <small>To break even it would have to sell "
        "for $103.95 (Standard service, $59.95 fee).</small>"
    ) in page
    # A grade with a price doesn't need it.
    assert page.count("To break even") == 3  # TAG 10, TAG 9 and Beckett 9
