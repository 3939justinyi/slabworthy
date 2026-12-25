"""One real reading, of a card drawn here. It costs a fraction of a cent.

Run it with: pytest --live
"""

import io

import pytest
from PIL import Image, ImageDraw, ImageFont

from cards import claude


def drawn_card():
    """A plain made-up Furret, as a photo of a card on white paper."""
    picture = Image.new("RGB", (900, 1200), "white")
    draw = ImageDraw.Draw(picture)

    def write(x, y, text, size):
        draw.text((x, y), text, fill="black", font=ImageFont.load_default(size))

    draw.rounded_rectangle((135, 160, 765, 1040), 30, fill=(245, 214, 60))
    draw.rectangle((165, 190, 735, 1010), fill=(225, 225, 225))
    write(190, 205, "STAGE 1", 20)
    write(190, 232, "Furret", 54)
    write(610, 240, "HP 110", 34)
    draw.rectangle((190, 310, 710, 660), fill=(150, 200, 235), outline="black")
    draw.ellipse((330, 390, 570, 610), fill=(170, 120, 70))
    write(190, 720, "Tail Smash", 38)
    write(620, 720, "90", 38)
    write(190, 780, "Flip a coin. If tails, this attack does nothing.", 22)
    write(190, 900, "weakness: Fighting    resistance: none    retreat: 1", 20)
    write(190, 960, "136/189", 30)
    write(400, 968, "©2020 Pokémon / Nintendo / Creatures", 18)
    out = io.BytesIO()
    picture.save(out, "JPEG", quality=92)
    return out.getvalue()


@pytest.mark.live
def test_claude_reads_a_drawn_card(request):
    if not request.config.getoption("--live"):
        pytest.skip("needs --live")
    # Ask only yes or no: an assert on the key itself would print it on failure.
    if not claude.is_set_up():
        pytest.skip("needs CARD_ID_API_KEY")

    read = claude.read_card(drawn_card())

    reading = read.reading
    assert reading.name == "Furret"
    assert (reading.number, reading.set_size) == ("136", "189")
    assert reading.is_pokemon_card and reading.in_english
    # Neither is on the card, so neither may be made up.
    assert (reading.set_code, reading.stamp) == ("", "")
    assert read.input_tokens > 0 and read.output_tokens > 0
