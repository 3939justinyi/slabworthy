"""Reading a card with Claude. Every reply here is fake."""

import base64
import io
import traceback

import httpx2
import pytest
from PIL import Image

from cards import claude, photo_check


def photo(size=(600, 800), colour=(200, 180, 40), **save):
    out = io.BytesIO()
    Image.new("RGB", size, colour).save(out, "JPEG", **save)
    return out.getvalue()


def sent_picture(fake):
    source = fake.sent["messages"][0]["content"][0]["source"]
    assert source["media_type"] == "image/jpeg"
    return Image.open(io.BytesIO(base64.b64decode(source["data"])))


def test_what_is_read_comes_back_with_its_cost(fake_claude):
    read = claude.read_card(photo(), "claude-sonnet-5-6")

    assert read.reading.model_dump() == fake_claude.reading
    # 5,000 tokens in at $2 a million, and 100 out at $10.
    assert read.cost("claude-sonnet-5-6") == pytest.approx(0.011)
    assert read.cost("claude-haiku-5-5") == pytest.approx(0.00055)


def test_unreadable_fields_stay_empty(fake_claude):
    fake_claude.reading |= {"number": "", "set_size": "", "set_code": ""}

    reading = claude.read_card(photo()).reading

    assert (reading.number, reading.set_size, reading.set_code) == ("", "", "")


def test_the_request_asks_for_structured_output_at_low_effort(fake_claude):
    claude.read_card(photo())

    sent = fake_claude.sent
    assert sent["model"] == claude.DEFAULT_MODEL == "claude-sonnet-5-6"
    assert sent["output_config"]["effort"] == "low"
    schema = sent["output_config"]["format"]["schema"]
    assert sent["output_config"]["format"]["type"] == "json_schema"
    assert set(schema["required"]) == set(claude.CardReading.model_fields)
    assert schema["additionalProperties"] is False
    assert fake_claude.requests[0].extensions["timeout"]["read"] == 30


def test_only_the_card_id_key_is_used(fake_claude, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "someone-elses-key")
    monkeypatch.setenv("ANTHROPIC_AUTH_TOKEN", "someone-elses-token")

    claude.read_card(photo())

    headers = str(dict(fake_claude.requests[0].headers.multi_items()))
    assert "someone-elses" not in headers
    # The mock shows the key is there without printing it in a real run.
    sent = fake_claude.requests[0].headers
    assert "test-card-key" in f"{sent.get('x-api-key')} {sent.get('authorization')}"


def test_without_a_key_nothing_is_sent(settings, monkeypatch):
    # Even with another key around. The network is blocked, so a request would fail.
    monkeypatch.setenv("ANTHROPIC_API_KEY", "someone-elses-key")
    settings.CARD_ID_API_KEY = ""

    with pytest.raises(claude.NotSetUp):
        claude.read_card(photo())


def test_the_network_is_blocked_under_the_anthropic_package(settings):
    settings.CARD_ID_API_KEY = "test-card-key"

    with pytest.raises(pytest.fail.Exception, match="tried to use the network"):
        claude.read_card(photo())


def test_the_photo_is_turned_upright_and_loses_its_metadata(fake_claude):
    picture = Image.new("RGB", (800, 600), (10, 10, 200))
    picture.paste((200, 10, 10), (0, 0, 800, 100))  # a red band along the top
    exif = Image.Exif()
    exif[0x0112] = 6  # turn a quarter clockwise to view
    exif[0x8825] = {1: "N", 2: (40.0, 41.0, 21.0)}  # where it was taken
    out = io.BytesIO()
    picture.save(out, "JPEG", exif=exif, comment=b"secret place", xmp=b"<gps/>")

    claude.read_card(out.getvalue())

    sent = sent_picture(fake_claude)
    assert sent.size == (600, 800)
    assert sent.getpixel((590, 400))[0] > 150  # the band is now down the right
    assert sent.getpixel((10, 400))[2] > 150
    assert not sent.getexif()
    assert not {"exif", "xmp", "comment", "icc_profile"} & set(sent.info)


@pytest.mark.parametrize(
    "given, expected",
    [
        # From Anthropic's table for the larger image tier.
        ((1000, 1000), (1000, 1000)),
        ((2000, 1500), (2000, 1500)),
        ((3840, 2160), (2576, 1449)),
        ((2160, 3840), (1449, 2576)),
    ],
)
def test_photos_are_shrunk_as_the_model_would(given, expected):
    assert claude.resized_size(*given) == expected


def test_an_iphone_photo_is_shrunk_to_fit_and_no_further(fake_claude):
    claude.read_card(photo((4032, 3024)))

    width, height = sent_picture(fake_claude).size
    patches = -(-width // 28) * -(-height // 28)
    assert 4700 < patches <= claude.MAX_PATCHES
    assert width / height == pytest.approx(4 / 3, rel=0.001)


@pytest.mark.parametrize("data", [b"not a photo", photo()[:200]])
def test_a_file_that_is_not_a_photo_is_never_sent(fake_claude, data):
    with pytest.raises(claude.BadPhoto):
        claude.read_card(data)

    assert fake_claude.requests == []


def error(kind, message="nope", code=None):
    body = {"type": kind, "message": message}
    if code:
        body["details"] = {"error_code": code}
    return body


@pytest.mark.parametrize(
    "status, body, expected",
    [
        (429, error("rate_limit_error"), claude.Busy),
        (500, error("api_error"), claude.Busy),
        (529, error("overloaded_error"), claude.Busy),
        (504, error("timeout_error"), claude.TimedOut),
        (
            429,
            error("rate_limit_error", code="enforced_spend_limit_reached"),
            claude.SpendLimitReached,
        ),
        (
            400,
            error(
                "invalid_request_error",
                "You have reached your specified API usage limits. You will "
                "regain access on 2027-01-01.",
            ),
            claude.SpendLimitReached,
        ),
        (
            400,
            error(
                "invalid_request_error",
                "You have reached your specified workspace API usage limits.",
            ),
            claude.SpendLimitReached,
        ),
        (
            400,
            error("invalid_request_error", "Your credit balance is too low."),
            claude.SpendLimitReached,
        ),
        (402, error("billing_error"), claude.SpendLimitReached),
        (400, error("invalid_request_error"), claude.CardReaderError),
        (401, error("authentication_error"), claude.AccessDenied),
        (403, error("permission_error"), claude.AccessDenied),
        (404, error("not_found_error"), claude.AccessDenied),
    ],
)
def test_failed_replies_become_clear_errors(fake_claude, status, body, expected):
    fake_claude.status, fake_claude.error_body = status, body

    with pytest.raises(claude.CardReaderError) as raised:
        claude.read_card(photo())

    assert type(raised.value) is expected
    assert str(raised.value) == expected.message
    assert len(fake_claude.requests) == 1  # no retries


@pytest.mark.parametrize(
    "failure, expected",
    [(httpx2.ReadTimeout, claude.TimedOut), (httpx2.ConnectError, claude.Busy)],
)
def test_network_failures_become_clear_errors(fake_claude, failure, expected):
    fake_claude.raises = failure

    with pytest.raises(expected):
        claude.read_card(photo())

    assert len(fake_claude.requests) == 1


@pytest.mark.parametrize(
    "stop_reason, text, expected",
    [
        ("refusal", "I can't help with that.", claude.Refused),
        ("max_tokens", '{"name": "Fur', claude.CardReaderError),
        ("schema_enforcement_failed", "", claude.CardReaderError),
        ("end_turn", '{"name": "Furret"}', claude.CardReaderError),
    ],
)
def test_an_unusable_answer_is_an_error(fake_claude, stop_reason, text, expected):
    fake_claude.stop_reason, fake_claude.text = stop_reason, text

    with pytest.raises(expected) as raised:
        claude.read_card(photo())

    assert type(raised.value) is expected


def test_the_key_is_never_logged_or_left_in_a_traceback(fake_claude, caplog):
    fake_claude.status = 401
    fake_claude.error_body = error("authentication_error", "bad key test-card-key")

    with pytest.raises(claude.CardReaderError) as raised:
        claude.read_card(photo())

    shown = "".join(traceback.format_exception(raised.value))
    assert "test-card-key" not in shown + caplog.text
    assert "AuthenticationError, status 401" in caplog.text


def test_the_lock_covers_preparing_the_photo_and_not_the_call(
    fake_claude, monkeypatch
):
    held = {}
    prepare, handle = claude.prepare_photo, fake_claude.handle

    def preparing(data):
        held["preparing"] = photo_check.one_at_a_time.locked()
        return prepare(data)

    def calling(transport, request):
        held["calling"] = photo_check.one_at_a_time.locked()
        return handle(transport, request)

    monkeypatch.setattr(claude, "prepare_photo", preparing)
    fake_claude.handle = calling

    claude.read_card(photo())

    assert held == {"preparing": True, "calling": False}


@pytest.mark.parametrize(
    "stop_reason, text",
    [("refusal", "No."), ("max_tokens", "{"), ("end_turn", "{}")],
)
def test_an_unusable_answer_still_says_what_it_used(fake_claude, stop_reason, text):
    fake_claude.stop_reason, fake_claude.text = stop_reason, text

    with pytest.raises(claude.CardReaderError) as raised:
        claude.read_card(photo())

    assert (raised.value.input_tokens, raised.value.output_tokens) == (5000, 100)
