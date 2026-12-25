"""The list of night photos. The files here are empty, so none can be opened."""

import pytest

from evaluation import photo_sets

# The names run past a change of length, where sorting them as text goes wrong.
NAMES = [f"IMG_{number}.jpg" for number in range(980, 1024)]


def folder_of(tmp_path, names):
    for name in names:
        (tmp_path / name).write_bytes(b"")
    return tmp_path


def test_the_names_go_to_the_cards_in_number_order_front_then_back(tmp_path):
    cards = photo_sets.night_list(folder_of(tmp_path, [*NAMES, ".DS_Store"]))

    assert list(cards) == [str(n) for n in range(43, 66) if n != 51]
    assert cards["43"]["front"] == "IMG_980.jpg"
    assert cards["43"]["back"] == "IMG_981.jpg"
    assert cards["65"]["front"] == "IMG_1022.jpg"
    assert cards["65"]["back"] == "IMG_1023.jpg"
    assert {card["front_top"] for card in cards.values()} == {"up"}
    assert {card["back_top"] for card in cards.values()} == {"up"}


@pytest.mark.parametrize("names", [NAMES[:-1], [*NAMES, "IMG_2000.jpg"], []])
def test_anything_but_44_photos_stops(tmp_path, names):
    with pytest.raises(ValueError, match=f"exactly 44 .* but has {len(names)}"):
        photo_sets.night_list(folder_of(tmp_path, names))


def test_a_file_that_is_not_a_jpeg_stops(tmp_path):
    names = [*NAMES[:-1], "IMG_1023.HEIC"]

    with pytest.raises(ValueError, match="Not JPEG photos .* IMG_1023.HEIC"):
        photo_sets.night_list(folder_of(tmp_path, names))


def test_a_missing_folder_stops(tmp_path):
    with pytest.raises(ValueError, match="no folder"):
        photo_sets.night_list(tmp_path / "Photos at night")


def test_the_night_set_has_the_unsleeved_cards_only():
    assert photo_sets.in_set("night", ["39", "43", "51", "65"]) == ["43", "65"]
    assert photo_sets.in_set("first", ["39", "43"]) == ["39", "43"]


def test_each_set_has_its_own_results_files():
    assert photo_sets.tag("first", "held_back") == "held_back"
    assert photo_sets.tag("night", "held_back") == "night_held_back"
