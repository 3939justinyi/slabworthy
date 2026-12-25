"""Adding a card from a photo: the page, the limits and the record of each try.

Claude and TCGdex are both faked.
"""

import io
from datetime import UTC, datetime, timedelta

import pytest
import requests
from django.contrib.auth.models import User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse
from django.utils import timezone
from PIL import Image

from cards import claude, readings
from cards.demo import DEMO_PREFIX
from cards.models import CollectionItem, PhotoReading

pytestmark = pytest.mark.django_db

PAGE = reverse("add_card_search")
UPLOAD = reverse("card_from_photo")

# 10 pm on Christmas Eve in New York, which is already the 25th in UTC.
NOW = datetime(2026, 12, 25, 3, 0, tzinfo=UTC)
NEW_YORK_MIDNIGHT = datetime(2026, 12, 24, 5, 0, tzinfo=UTC)


def jpeg(fmt="JPEG"):
    out = io.BytesIO()
    Image.new("RGB", (600, 800)).save(out, fmt)
    return out.getvalue()


def upload(client, photo=None):
    data = {}
    photo = jpeg() if photo is None else photo
    if photo:
        data["photo"] = SimpleUploadedFile("IMG_1.jpg", photo, "image/jpeg")
    return client.post(UPLOAD, data, headers={"HX-Request": "true"})


def shown(response):
    """The page's words, with the apostrophes readable."""
    assert response.status_code == 200
    return response.content.decode().replace("&#x27;", "'")


def log_in(client, username):
    user = User.objects.create_user(username=username)
    client.force_login(user)
    return user


def made(user, count, created_at=None, is_demo=False):
    """Earlier tries, by default just now."""
    rows = [
        PhotoReading.objects.create(user=user, model="m", is_demo=is_demo)
        for _ in range(count)
    ]
    if created_at:
        pks = [row.pk for row in rows]
        PhotoReading.objects.filter(pk__in=pks).update(created_at=created_at)


@pytest.fixture
def user(client):
    return log_in(client, "ash")


@pytest.fixture
def tcgdex(fake_tcgdex):
    """TCGdex with one Furret numbered 136."""
    fake_tcgdex.responses["cards"] = [
        {"id": "swsh3-136", "localId": "136", "name": "Furret"}
    ]
    fake_tcgdex.responses["sets"] = [
        {"id": "swsh3", "name": "Darkness Ablaze", "cardCount": {"official": 189}},
        {"id": "other", "name": "Other Set", "cardCount": {"official": 50}},
    ]
    return fake_tcgdex


@pytest.fixture
def clock(monkeypatch):
    monkeypatch.setattr(timezone, "now", lambda: NOW)


def test_the_photo_input_sits_above_the_search_boxes(client, user, fake_claude):
    page = shown(client.get(PAGE))

    assert page.index('type="file"') < page.index('name="number"')
    assert 'accept="image/jpeg"' in page
    assert 'hx-trigger="change, submit"' in page
    assert "Try again</button>" in page
    assert "sent to Claude to be read. Slabworthy doesn't keep it." in page
    assert "autofocus" not in page
    heading = page.index("<h2>Or search for a card</h2>")
    assert page.index('type="file"') < heading < page.index('name="name"')


def test_without_a_key_there_is_no_photo_input(client, user):
    page = shown(client.get(PAGE))

    assert 'type="file"' not in page
    assert 'name="number"' in page and "autofocus" in page
    assert "<h2>Search for a card</h2>" in page


def test_the_best_match_comes_first_and_nothing_is_added(
    client, user, fake_claude, tcgdex
):
    tcgdex.responses["cards"].insert(
        0, {"id": "other-136", "localId": "136", "name": "Furret"}
    )

    response = upload(client)

    page = shown(response)
    best = reverse("add_card", args=["swsh3-136"])
    other = reverse("add_card", args=["other-136"])
    assert page.index("Best match") < page.index(best)
    assert page.index(best) < page.index("Other cards it could be")
    assert page.index("Other cards it could be") < page.index(other)
    assert "stamp on it" not in page
    assert not CollectionItem.objects.exists()


def test_what_was_read_fills_the_search_boxes(client, user, fake_claude, tcgdex):
    fake_claude.reading["number"] = "SWSH EN 136"

    page = shown(upload(client))

    assert 'id="card-search" hx-swap-oob="true"' in page
    assert 'name="name" value="Furret"' in page
    assert 'name="number" value="136"' in page
    assert "autofocus" not in page
    assert "<h2>Not right? Fix it or search</h2>" in page


def test_a_single_match_has_no_list_of_others(client, user, fake_claude, tcgdex):
    page = shown(upload(client))

    assert "Best match" in page
    assert "Other cards it could be" not in page


def test_an_original_and_its_reprint_come_with_a_note(
    client, user, fake_claude, tcgdex
):
    tcgdex.responses["sets/30th-c"]["cards"] = [
        {"id": "30th-c-009", "localId": "009", "name": "Furret"}
    ]

    page = shown(upload(client))

    assert "a reprint has a 25 or 30 stamp on it, and the original doesn't" in page
    assert reverse("add_card", args=["30th-c-009"]) in page


@pytest.mark.parametrize(
    "changes, message",
    [
        ({"is_pokemon_card": False, "name": ""}, "doesn't look like a Pokémon card"),
        ({"in_english": False}, "isn't in English"),
    ],
)
def test_no_matches_for_what_is_not_an_english_card(
    client, user, fake_claude, tcgdex, changes, message
):
    fake_claude.reading |= changes

    page = shown(upload(client))

    assert message in page
    assert "Best match" not in page
    assert "card-search" not in page  # what the person typed is left alone
    assert tcgdex.calls == []


def test_nothing_matching_is_said_and_the_boxes_filled(
    client, user, fake_claude, tcgdex
):
    fake_claude.reading["name"] = "Missingno"

    page = shown(upload(client))

    assert "No card matches what was read" in page
    assert 'name="name" value="Missingno"' in page


def test_a_reprint_is_not_offered_on_its_name_alone(
    client, user, fake_claude, tcgdex
):
    # The number couldn't be read and there's no stamp.
    fake_claude.reading["number"] = ""
    tcgdex.responses["sets/cel25cc"]["cards"] = [
        {"id": "cel25cc-CC009", "localId": "CC009", "name": "Furret"}
    ]

    page = shown(upload(client))

    assert "No card matches what was read" in page
    assert "Best match" not in page and "cel25cc" not in page
    assert 'name="name" value="Furret"' in page


def test_tcgdex_being_down_keeps_what_was_read(client, user, fake_claude, tcgdex):
    tcgdex.error = requests.ConnectionError()

    page = shown(upload(client))

    assert "Couldn't reach TCGdex" in page
    assert 'name="name" value="Furret"' in page


@pytest.mark.parametrize(
    "error",
    [
        claude.NotSetUp,
        claude.BadPhoto,
        claude.TimedOut,
        claude.Busy,
        claude.Refused,
        claude.AccessDenied,
        claude.SpendLimitReached,
        claude.CardReaderError,
    ],
)
def test_every_reading_error_is_shown(client, user, fake_claude, monkeypatch, error):
    def fail(*args):
        raise error

    monkeypatch.setattr(claude, "read_card", fail)

    assert error.message in shown(upload(client))


def test_every_reading_error_has_been_listed_above():
    assert len(claude.CardReaderError.__subclasses__()) == 7


def test_an_upload_without_a_key_says_so_and_records_nothing(client, user):
    assert claude.NotSetUp.message in shown(upload(client))
    assert not PhotoReading.objects.exists()


@pytest.mark.parametrize(
    "photo, message",
    [
        (jpeg("PNG"), "Only JPEG photos"),
        (b"not a photo", "Only JPEG photos"),
        (b"", "Choose a photo first."),
    ],
)
def test_a_file_that_fails_the_checks_is_not_sent(
    client, user, fake_claude, photo, message
):
    assert message in shown(upload(client, photo))
    assert fake_claude.requests == []
    assert not PhotoReading.objects.exists()


def test_a_photo_that_is_too_large_is_refused(client, user, fake_claude, settings):
    settings.FILE_UPLOAD_MAX_MEMORY_SIZE = 100

    assert "too large" in shown(upload(client))
    assert not PhotoReading.objects.exists()


def test_a_try_is_recorded_before_claude_is_called(
    client, user, fake_claude, tcgdex
):
    seen = []
    handle = fake_claude.handle

    def calling(transport, request):
        seen.extend(PhotoReading.objects.values_list("user", "input_tokens"))
        return handle(transport, request)

    fake_claude.handle = calling

    upload(client)

    assert seen == [(user.pk, None)]
    row = PhotoReading.objects.get()
    assert (row.model, row.input_tokens, row.output_tokens) == (
        "claude-sonnet-5-6",
        5000,
        100,
    )
    assert row.created_at


@pytest.mark.parametrize(
    "setup, tokens",
    [({"status": 500}, (None, None)), ({"stop_reason": "refusal"}, (5000, 100))],
)
def test_a_failed_reading_still_counts(client, user, fake_claude, setup, tokens):
    fake_claude.error_body = {"type": "api_error", "message": "no"}
    for name, value in setup.items():
        setattr(fake_claude, name, value)

    upload(client)

    row = PhotoReading.objects.get()
    assert (row.input_tokens, row.output_tokens) == tokens


def refused(response, message):
    assert message in shown(response)
    assert "Best match" not in shown(response)


def test_the_limit_for_one_person(client, user, fake_claude, tcgdex):
    made(user, 24)

    assert "Best match" in shown(upload(client))
    refused(upload(client), "You've had your 25 photo readings")

    assert len(fake_claude.requests) == 1
    assert PhotoReading.objects.count() == 25  # the refused try isn't recorded


def test_a_demo_account_gets_three(client, fake_claude, tcgdex):
    log_in(client, DEMO_PREFIX + "abc")

    for _ in range(3):
        assert "Best match" in shown(upload(client))
    refused(upload(client), "The demo can read 3 photos a day.")

    assert len(fake_claude.requests) == 3


def test_the_limit_for_the_whole_site(client, user, fake_claude, tcgdex):
    # Other people's, including accounts since deleted.
    made(User.objects.create_user(username="gary"), 50)
    made(None, 49)

    assert "Best match" in shown(upload(client))
    log_in(client, "misty")
    refused(upload(client), "read all the photos it can today")

    assert len(fake_claude.requests) == 1
    assert PhotoReading.objects.count() == 100


def test_all_demo_accounts_share_a_limit(client, fake_claude, tcgdex):
    # 29 by demo accounts since deleted.
    made(None, 29, is_demo=True)
    log_in(client, DEMO_PREFIX + "abc")

    assert "Best match" in shown(upload(client))
    log_in(client, DEMO_PREFIX + "def")
    refused(upload(client), "Demo accounts have read all the photos they can today.")

    assert len(fake_claude.requests) == 1
    assert PhotoReading.objects.count() == 30  # the refused try isn't recorded
    # People with accounts of their own carry on.
    log_in(client, "ash")
    assert "Best match" in shown(upload(client))


def test_yesterdays_demo_readings_do_not_count(client, fake_claude, tcgdex, clock):
    made(None, 30, NEW_YORK_MIDNIGHT - timedelta(seconds=1), is_demo=True)
    log_in(client, DEMO_PREFIX + "abc")

    assert "Best match" in shown(upload(client))


def test_a_row_remembers_a_demo_after_the_account_is_deleted(
    client, fake_claude, tcgdex
):
    demo = log_in(client, DEMO_PREFIX + "abc")
    upload(client)
    log_in(client, "ash")
    upload(client)

    demo.delete()

    rows = PhotoReading.objects.order_by("pk")
    assert [(row.user_id is None, row.is_demo) for row in rows] == [
        (True, True),
        (False, False),
    ]


def test_the_numbers_are_as_agreed():
    assert (readings.PER_PERSON, readings.PER_DEMO) == (25, 3)
    assert (readings.ALL_DEMOS, readings.WHOLE_SITE) == (30, 100)


def test_the_day_starts_at_midnight_in_new_york(
    client, user, fake_claude, tcgdex, clock
):
    # Before it, though the same date in UTC as much of the day being counted.
    made(user, 25, NEW_YORK_MIDNIGHT - timedelta(seconds=1))

    assert "Best match" in shown(upload(client))


def test_this_evening_still_counts_after_midnight_in_utc(
    client, user, fake_claude, clock
):
    made(user, 25, NEW_YORK_MIDNIGHT)

    refused(upload(client), "You've had your 25")


def test_a_row_outlives_its_user(user):
    made(user, 1)

    user.delete()

    assert PhotoReading.objects.get().user is None


def test_the_admin_shows_what_each_one_cost(admin_client, user):
    PhotoReading.objects.create(
        user=user, model="claude-sonnet-5-6", input_tokens=5000, output_tokens=100
    )
    PhotoReading.objects.create(user=None, model="claude-sonnet-5-6")

    page = admin_client.get(reverse("admin:cards_photoreading_changelist"))

    text = page.content.decode()
    assert "$0.0110" in text and "ash" in text
    add = admin_client.get(reverse("admin:cards_photoreading_add"))
    assert add.status_code == 403


def test_uploading_needs_a_login_and_a_post(client, fake_claude):
    assert upload(client).url.startswith(reverse("login"))

    log_in(client, "ash")
    assert client.get(UPLOAD).status_code == 405
