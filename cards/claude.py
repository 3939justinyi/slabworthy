"""Everything that calls Claude: reading what's printed on a card from a photo.

Claude only reads. Finding that card on TCGdex is cards/identify.py's job.
Nothing here touches the database, and nothing is written to disk.
"""

import base64
import io
import logging
import math
from dataclasses import dataclass
from typing import Literal

import anthropic
from django.conf import settings
from PIL import Image, ImageOps
from pydantic import BaseModel, Field, ValidationError

from .photo_check import one_at_a_time

logger = logging.getLogger(__name__)

# US dollars per million tokens, (input, output). The Haiku price is for
# requests up to 100,000 tokens, far more than one photo.
PRICES = {
    "claude-haiku-5-5": (0.10, 0.50),
    "claude-sonnet-5-6": (2.00, 10.00),
}
DEFAULT_MODEL = "claude-sonnet-5-6"
EFFORT = "low"
TIMEOUT_SECONDS = 30
MAX_TOKENS = 4096  # thinking counts too; only what's used is billed

# The largest image both models look at without shrinking it themselves: a
# longest side, and a number of 28 x 28 pixel patches.
MAX_EDGE = 2576
MAX_PATCHES = 4784
PATCH = 28
JPEG_QUALITY = 90

PROMPT = (
    "This should be a photo of the front of a Pokémon card. Report only what "
    "you can read on it in this photo. If something isn't printed or you can't "
    "read it, leave it empty. Never guess, and never fill a field from the "
    "artwork or from what you know about the card."
)


class CardReading(BaseModel):
    """What's printed on the card. An empty string means it couldn't be read."""

    is_pokemon_card: bool = Field(
        description="Whether the photo shows a Pokémon Trading Card Game card."
    )
    in_english: bool = Field(description="Whether the card is printed in English.")
    name: str = Field(
        description=(
            "The card's name as printed at the top, including symbols such as "
            "♀, ♂, ☆ or δ and endings such as ex, V or GX. Not the HP or the stage."
        )
    )
    number: str = Field(
        description=(
            "The collector number in a bottom corner: the part before the slash, "
            "or the whole code where there's no slash, such as SWSH020. Keep any "
            "letters and leading zeros. Some newer promos print a set code, the "
            "language and a number with no slash, such as SVP EN 045 or "
            "MEP EN 012. There the number is only 045 or 012."
        )
    )
    set_size: str = Field(
        description=(
            "The part after the slash, such as 102 or RC25. Empty if there's no slash."
        )
    )
    set_code: str = Field(
        description=(
            "The short set code printed as letters or digits beside the number, "
            "such as PRE, without the language letters such as EN. On SVP EN 045 "
            "it is SVP, and on MEP EN 012 it is MEP. Empty if none is printed. A "
            "set symbol or a regulation mark is not a set code."
        )
    )
    stamp: Literal["", "25th", "30th"] = Field(
        description=(
            "An anniversary stamp on the front of the card: 25th or 30th. "
            "Empty if there's none."
        )
    )


@dataclass(frozen=True)
class Read:
    reading: CardReading
    input_tokens: int
    output_tokens: int

    def cost(self, model):
        """What the call cost in US dollars."""
        return cost(model, self.input_tokens, self.output_tokens)


def cost(model, input_tokens, output_tokens):
    """What a call that used these tokens cost in US dollars."""
    input_price, output_price = PRICES[model]
    return (input_tokens * input_price + output_tokens * output_price) / 1_000_000


class CardReaderError(Exception):
    """The card couldn't be read. str() of it is safe to show on a page."""

    message = "The card couldn't be read. Try again."
    # Set when Claude did answer, so the call is paid for all the same.
    input_tokens = None
    output_tokens = None

    def __init__(self):
        super().__init__(self.message)


class NotSetUp(CardReaderError):
    message = "Reading cards from photos isn't set up."


class BadPhoto(CardReaderError):
    message = "That file isn't a photo that can be read."


class TimedOut(CardReaderError):
    message = "Reading the card took too long. Try again."


class Busy(CardReaderError):
    message = "The card reader is busy or can't be reached. Try again in a minute."


class Refused(CardReaderError):
    message = "The card reader wouldn't read this photo."


class AccessDenied(CardReaderError):
    """A bad key, no permission or a missing model: every photo would fail."""

    message = "The card reader isn't set up correctly, so it can't read photos."


class SpendLimitReached(CardReaderError):
    message = "The card reader has reached its spending limit. Try again later."


def is_set_up():
    return bool(settings.CARD_ID_API_KEY)


def read_card(photo_bytes, model=DEFAULT_MODEL):
    """Ask Claude what's printed on the card in this photo."""
    if not is_set_up():
        raise NotSetUp
    # A large photo takes hundreds of MB to prepare, so this takes turns with the
    # centering check. The lock is let go before the call, which can be slow.
    with one_at_a_time:
        image = prepare_photo(photo_bytes)
    # The key is always passed in, so the SDK never looks for ANTHROPIC_API_KEY.
    # No retries: TIMEOUT_SECONDS is then the longest anyone waits.
    client = anthropic.Anthropic(
        api_key=settings.CARD_ID_API_KEY,
        timeout=TIMEOUT_SECONDS,
        max_retries=0,
    )
    # "from None" below keeps the request, which holds the key, out of tracebacks.
    try:
        with client:
            response = client.messages.create(
                model=model,
                max_tokens=MAX_TOKENS,
                output_config={
                    "effort": EFFORT,
                    "format": {
                        "type": "json_schema",
                        "schema": anthropic.transform_schema(CardReading),
                    },
                },
                messages=[
                    {
                        "role": "user",
                        "content": [
                            {
                                "type": "image",
                                "source": {
                                    "type": "base64",
                                    "media_type": "image/jpeg",
                                    "data": base64.b64encode(image).decode("ascii"),
                                },
                            },
                            {"type": "text", "text": PROMPT},
                        ],
                    }
                ],
            )
    except anthropic.APIError as error:
        # Only the kind of error and its ID, never anything that was sent.
        logger.error(
            "Claude request failed: %s, status %s, request %s",
            type(error).__name__,
            getattr(error, "status_code", None),
            getattr(error, "request_id", None),
        )
        raise _our_error(error) from None

    usage = response.usage
    try:
        reading = _reading_in(response)
    except CardReaderError as error:
        error.input_tokens = usage.input_tokens
        error.output_tokens = usage.output_tokens
        raise
    return Read(reading, usage.input_tokens, usage.output_tokens)


def _reading_in(response):
    """The CardReading in Claude's answer."""
    if response.stop_reason == "refusal":
        logger.error("Claude refused to read a card")
        raise Refused
    # Any other early stop can leave the answer cut short or the wrong shape.
    if response.stop_reason != "end_turn":
        logger.error("Claude stopped early: %s", response.stop_reason)
        raise CardReaderError
    text = "".join(block.text for block in response.content if block.type == "text")
    try:
        return CardReading.model_validate_json(text)
    except ValidationError:
        logger.error("Claude's answer didn't match CardReading")
        raise CardReaderError from None


def _our_error(error):
    if isinstance(error, anthropic.APITimeoutError):
        return TimedOut()
    if isinstance(error, anthropic.APIConnectionError):
        return Busy()
    if not isinstance(error, anthropic.APIStatusError):
        return CardReaderError()
    # A spend limit you set yourself, or an empty credit balance, arrives as an
    # ordinary "bad request" that only its message tells apart.
    message = error.api_message or ""
    if (
        isinstance(error, anthropic.EnforcedSpendLimitReachedError)
        or error.status_code == 402
        or message.startswith("You have reached your specified")
        or "credit balance is too low" in message
    ):
        return SpendLimitReached()
    if error.status_code in (401, 403, 404):
        return AccessDenied()
    if error.status_code == 504:
        return TimedOut()
    if error.status_code == 429 or error.status_code >= 500:
        return Busy()
    return CardReaderError()


def resized_size(width, height):
    """The largest size of this shape that Claude won't shrink itself."""

    def fits(w, h):
        across, down = math.ceil(w / PATCH), math.ceil(h / PATCH)
        return max(across, down) * PATCH <= MAX_EDGE and across * down <= MAX_PATCHES

    if fits(width, height):
        return width, height
    if height > width:
        return resized_size(height, width)[::-1]
    # Search for the longest side that fits. low always does and high never does.
    low, high = 1, width
    while low + 1 < high:
        middle = (low + high) // 2
        if fits(middle, max(round(middle * height / width), 1)):
            low = middle
        else:
            high = middle
    return low, max(round(low * height / width), 1)


def prepare_photo(photo_bytes):
    """The photo upright, no bigger than needed, as a new JPEG in memory.

    Only the pixels are copied across, so nothing else in the file, such as
    where an iPhone says it was taken, is ever sent.
    """
    try:
        with Image.open(io.BytesIO(photo_bytes)) as photo:
            # Phones store the picture sideways and record the turn in EXIF.
            ImageOps.exif_transpose(photo, in_place=True)
            if photo.mode != "RGB":
                photo = photo.convert("RGB")
            size = resized_size(*photo.size)
            clean = Image.new("RGB", size)
            clean.paste(photo.resize(size, Image.Resampling.LANCZOS))
    except (
        Image.DecompressionBombError,
        OSError,  # includes files that aren't pictures at all
        SyntaxError,  # Pillow raises these two for some damaged files
        ValueError,
    ):
        raise BadPhoto from None
    output = io.BytesIO()
    clean.save(output, "JPEG", quality=JPEG_QUALITY)
    return output.getvalue()
