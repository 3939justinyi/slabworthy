"""The daily price job, with both APIs faked."""

import copy
import time
from datetime import timedelta
from decimal import Decimal

import pytest
import requests
from django.contrib.auth.models import User
from django.core.management import CommandError, call_command
from django.utils import timezone

from cards import demo, tcgdex
from cards.management.commands import update_prices
from cards.models import Card, CollectionItem, GradedPriceLookup, PriceSnapshot

from .conftest import FURRET, FakeResponse
from .test_demo_grading import age_the_lookups, load, three_cards  # noqa: F401
from .test_pricetracker import tracker  # noqa: F401 (a fixture)

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def sleeps(monkeypatch):
    """Records the waits instead of making them."""
    waits = []
    monkeypatch.setattr(time, "sleep", waits.append)
    return waits


def own(username, tcgdex_id, variant="normal", condition="NM"):
    user, _ = User.objects.get_or_create(username=username)
    card, _ = Card.objects.get_or_create(
        tcgdex_id=tcgdex_id,
        defaults={"name": tcgdex_id, "set_id": "swsh3", "set_name": "Set",
                  "number": "1", "supertype": "Pokemon"},
    )
    CollectionItem.objects.create(
        user=user, card=card, variant=variant, condition=condition
    )
    return card


def serve(fake, tcgdex_id, **changes):
    """Make the fake TCGdex know a card shaped like Furret."""
    fake.responses[f"cards/{tcgdex_id}"] = (
        copy.deepcopy(FURRET) | {"id": tcgdex_id} | changes
    )


def card_calls(fake):
    return sorted(path for path, _ in fake.calls if path.startswith("cards/"))


def run(capsys):
    call_command("update_prices")
    return capsys.readouterr().out


def saved():
    return {
        (s.card.tcgdex_id, s.variant): s.price_usd
        for s in PriceSnapshot.objects.filter(date=timezone.localdate())
    }


def test_each_card_is_fetched_once_and_every_owned_variant_saved(
    fake_tcgdex, capsys
):
    own("ash", "swsh3-136", "normal")
    own("ash", "swsh3-136", "normal", condition="LP")
    own("misty", "swsh3-136", "reverse")

    out = run(capsys)

    assert card_calls(fake_tcgdex) == ["cards/swsh3-136"]
    assert saved() == {
        ("swsh3-136", "normal"): Decimal("0.26"),
        ("swsh3-136", "reverse"): Decimal("0.42"),
    }
    assert "1 updated, 0 had no price, 0 failed, 0 already done" in out


def test_a_variant_nobody_owns_gets_no_price(fake_tcgdex, capsys):
    own("ash", "swsh3-136", "reverse")

    run(capsys)

    assert list(saved()) == [("swsh3-136", "reverse")]


def test_running_it_again_asks_for_nothing(fake_tcgdex, capsys):
    own("ash", "swsh3-136")
    run(capsys)
    fake_tcgdex.calls.clear()

    out = run(capsys)

    assert fake_tcgdex.calls == []
    assert "0 updated, 0 had no price, 0 failed, 1 already done" in out


def test_a_variant_added_since_is_picked_up(fake_tcgdex, capsys):
    own("ash", "swsh3-136", "normal")
    run(capsys)
    own("misty", "swsh3-136", "reverse")

    out = run(capsys)

    assert ("swsh3-136", "reverse") in saved()
    assert "1 updated" in out


def test_a_card_with_no_price_is_counted(fake_tcgdex, capsys):
    serve(fake_tcgdex, "swsh3-1", pricing=None)
    own("ash", "swsh3-1")

    out = run(capsys)

    assert saved() == {}
    assert "0 updated, 1 had no price, 0 failed" in out


def test_one_bad_card_doesnt_stop_the_rest(fake_tcgdex, sleeps, capsys):
    serve(fake_tcgdex, "swsh3-2", pricing="not a dict")
    own("ash", "swsh3-1")  # TCGdex has no such card
    own("ash", "swsh3-136")
    own("ash", "swsh3-2")  # unusable data

    out = run(capsys)

    assert list(saved()) == [("swsh3-136", "normal")]
    assert "1 updated, 0 had no price, 2 failed" in out
    assert "Failed: swsh3-1 (swsh3-1)." in out
    # A card TCGdex doesn't have isn't retried, and each card waits its turn.
    assert card_calls(fake_tcgdex).count("cards/swsh3-1") == 1
    assert sleeps == [update_prices.PAUSE_SECONDS] * 2


def test_a_503_is_retried(fake_tcgdex, monkeypatch, sleeps, capsys):
    own("ash", "swsh3-136")
    answers = [FakeResponse({}, 503), FakeResponse({}, 503)]

    def flaky(url, **kwargs):
        if url.endswith("swsh3-136") and answers:
            return answers.pop()
        return fake_tcgdex.get(url, **kwargs)

    monkeypatch.setattr(requests, "get", flaky)

    out = run(capsys)

    assert "1 updated" in out
    assert sleeps == [2, 4]


def test_it_exits_with_an_error_if_every_card_failed(fake_tcgdex, capsys):
    own("ash", "swsh3-136")
    own("ash", "swsh3-1")
    fake_tcgdex.error = requests.ConnectionError()

    with pytest.raises(CommandError, match="Every card"):
        call_command("update_prices")

    assert "0 updated, 0 had no price, 2 failed" in capsys.readouterr().out


def test_cards_already_done_dont_hide_that_the_rest_all_failed(
    fake_tcgdex, capsys
):
    own("ash", "swsh3-136")
    run(capsys)
    own("ash", "swsh3-1")

    with pytest.raises(CommandError):
        call_command("update_prices")


def test_with_no_cards_there_is_nothing_to_do(fake_tcgdex, capsys):
    out = run(capsys)

    assert "0 updated, 0 had no price, 0 failed" in out
    assert fake_tcgdex.calls == []


def test_a_run_that_hangs_is_ended(fake_tcgdex, monkeypatch):
    own("ash", "swsh3-136")
    monkeypatch.setattr(update_prices, "TIME_LIMIT_SECONDS", 1)
    # A request that never answers. time.sleep is faked, so wait another way.
    monkeypatch.setattr(requests, "get", lambda *args, **kwargs: _hang())

    with pytest.raises(SystemExit, match="time limit"):
        call_command("update_prices")


def _hang():
    end = time.monotonic() + 5
    while time.monotonic() < end:
        pass
    raise AssertionError("the time limit didn't end the run")


# Graded prices, for the sample cards only.


def test_sample_graded_prices_are_refreshed_only_after_a_week(
    three_cards, fake_tcgdex, capsys
):
    load()
    own("ash", "swsh3-136")  # someone else's card, never priced graded
    three_cards.calls.clear()

    age_the_lookups(6)
    run(capsys)
    assert three_cards.calls == []

    age_the_lookups(7)
    PriceSnapshot.objects.all().delete()
    fake_tcgdex.calls.clear()
    run(capsys)

    assert sorted(three_cards.calls) == [88642, 246720, 590027]
    assert GradedPriceLookup.objects.count() == 3
    # One fetch each serves both the raw and the graded prices.
    assert card_calls(fake_tcgdex) == [
        "cards/ex3-97",
        "cards/sv08-238",
        "cards/swsh3-136",
        "cards/swsh7-95",
    ]

    run(capsys)
    assert len(three_cards.calls) == 3


def test_stale_graded_prices_are_fetched_even_if_raw_prices_are_done(
    three_cards, capsys
):
    load()
    three_cards.calls.clear()
    GradedPriceLookup.objects.update(
        date=timezone.localdate() - timedelta(days=7)
    )

    out = run(capsys)

    assert "3 already done" in out
    assert len(three_cards.calls) == 3


def test_without_a_key_raw_prices_are_still_updated(
    three_cards, settings, capsys
):
    load()
    GradedPriceLookup.objects.all().delete()
    PriceSnapshot.objects.all().delete()
    three_cards.calls.clear()
    settings.PRICE_TRACKER_API_KEY = ""

    out = run(capsys)

    assert "aren't set up" in out
    assert "3 updated" in out
    assert three_cards.calls == []
