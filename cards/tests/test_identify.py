"""Finding the card on TCGdex from what was read off it. TCGdex is faked."""

import pytest

from cards import claude, identify

from .conftest import READING


def reading(**changes):
    empty = {"set_size": "", "set_code": "", "stamp": "", "number": ""}
    return claude.CardReading(**READING | empty | changes)


def found(card_id, name, number):
    """A card as TCGdex lists it in search results."""
    return {"id": card_id, "name": name, "localId": number}


def a_set(set_id, official, code="", cards=()):
    """One set, both in the list of sets and on its own."""
    summary = {"id": set_id, "name": f"Set {set_id}"}
    summary["cardCount"] = {"official": official, "total": official}
    record = summary | {"cards": list(cards)}
    if code:
        record["abbreviation"] = {"official": code}
    return summary, record


@pytest.fixture
def tcgdex_has(fake_tcgdex):
    """Put sets and number-search results into the fake TCGdex."""

    def has(sets, cards=()):
        fake_tcgdex.responses["sets"] = [summary for summary, _ in sets]
        for summary, record in sets:
            fake_tcgdex.responses[f"sets/{summary['id']}"] = record
        fake_tcgdex.responses["cards"] = list(cards)
        return fake_tcgdex

    return has


def ids(card_reading):
    return [card["id"] for card in identify.find_matches(card_reading)]


def paths(fake):
    return [path for path, _ in fake.calls]


ANNIVERSARIES = [
    a_set("base1", 102, "BS"),
    a_set(
        "cel25cc",
        25,
        cards=[
            found("cel25cc-CC001", "Blastoise", "CC001"),
            found("cel25cc-CC002", "Charizard", "CC002"),
            found("cel25cc-CC020", "Reshiram", "CC020"),
        ],
    ),
    a_set("30th-c", 30, cards=[found("30th-c-001", "Charizard", "001")]),
    a_set("cel25", 25),
    a_set("30th", 128, "30C"),
]


@pytest.mark.parametrize(
    "stamp, order",
    [
        ("25th", ["cel25cc-CC002", "base1-4", "30th-c-001"]),
        ("30th", ["30th-c-001", "base1-4", "cel25cc-CC002"]),
    ],
)
def test_a_matching_stamp_puts_its_reprint_first(tcgdex_has, stamp, order):
    tcgdex_has(ANNIVERSARIES, [found("base1-4", "Charizard", "4")])
    read = reading(name="Charizard", number="4", set_size="102", stamp=stamp)

    assert ids(read) == order


def test_without_a_stamp_the_reprints_are_listed_last(tcgdex_has):
    tcgdex_has(ANNIVERSARIES, [found("base1-4", "Charizard", "4")])
    read = reading(name="Charizard", number="4", set_size="102")

    assert ids(read) == ["base1-4", "cel25cc-CC002", "30th-c-001"]


def test_a_reprint_sets_own_numbers_are_ignored(tcgdex_has):
    # TCGdex's number 001 for the reprint isn't printed on any card.
    tcgdex_has(ANNIVERSARIES, [found("30th-c-001", "Charizard", "001")])

    read = reading(name="Charizard", number="1", set_size="102", stamp="25th")

    # Listed only as a reprint that might be it, after the other set's, and once.
    assert ids(read) == ["cel25cc-CC002", "30th-c-001"]


@pytest.mark.parametrize("stamp", ["30th", "25th", ""])
@pytest.mark.parametrize("number", ["016", "145"])  # 145 is past the set's 128
def test_a_card_that_fits_a_new_anniversary_set_comes_first(
    tcgdex_has, number, stamp
):
    # An older card shares its name, number and set size, and there's a reprint.
    older = a_set("old", 128)
    new = found(f"30th-{number}", "Charizard", number)
    fake = tcgdex_has(
        [*ANNIVERSARIES, older], [found(f"old-{number}", "Charizard", number), new]
    )
    read = reading(name="Charizard", number=number, set_size="128", stamp=stamp)

    assert ids(read) == [f"30th-{number}", f"old-{number}"]
    assert "sets/30th-c" not in paths(fake)


def test_a_30th_reshiram_read_as_25th_is_not_the_2021_reprint(tcgdex_has):
    tcgdex_has(ANNIVERSARIES, [found("30th-021", "Reshiram", "021")])
    read = reading(name="Reshiram", number="021", set_size="128", stamp="25th")

    assert ids(read) == ["30th-021"]


def test_a_reprint_is_found_by_name_even_with_no_number(tcgdex_has):
    fake = tcgdex_has(ANNIVERSARIES)

    assert ids(reading(name="Charizard", stamp="30th")) == [
        "30th-c-001",
        "cel25cc-CC002",
    ]
    assert "cards" not in paths(fake)


@pytest.mark.parametrize(
    "printed, number, code",
    [
        ("045", "045", ""),
        ("SVP EN 045", "045", "SVP"),
        ("MEP EN 012", "012", "MEP"),
        ("SVP 045", "045", "SVP"),
        ("SVPEN045", "045", "SVP"),
        ("mep012", "012", "mep"),
        ("SWSH020", "SWSH020", ""),  # no code to take off: this is the number
        ("TG05", "TG05", ""),
        ("", "", ""),
    ],
)
def test_a_code_in_front_of_the_number_is_taken_off(printed, number, code):
    assert identify.number_and_code(reading(number=printed)) == (number, code)


def test_a_promo_read_with_its_code_is_found(tcgdex_has):
    fake = tcgdex_has(
        [a_set("other", 100, "OTH"), a_set("svp", 225, "SVP")],
        [found("other-045", "Charmander", "045"), found("svp-045", "Charmander", "045")],
    )

    assert ids(reading(name="Charmander", number="SVP EN 045")) == [
        "svp-045",
        "other-045",
    ]
    searches = [params for path, params in fake.calls if path == "cards"]
    assert searches[0]["localId"] == "eq:45|045"


@pytest.mark.parametrize("number", ["", "199"])  # unreadable, or misread
def test_with_no_original_and_no_stamp_a_reprint_is_not_a_match(tcgdex_has, number):
    tcgdex_has(ANNIVERSARIES)

    assert ids(reading(name="Charizard", number=number)) == []


def test_a_reprint_never_comes_first_on_the_other_stamp(tcgdex_has):
    # Only the 25th set has a Reshiram, and no original is found.
    tcgdex_has(ANNIVERSARIES)

    assert ids(reading(name="Reshiram", stamp="30th")) == []
    assert ids(reading(name="Reshiram", stamp="25th")) == ["cel25cc-CC020"]


def test_a_card_in_another_language_matches_nothing(tcgdex_has):
    fake = tcgdex_has(ANNIVERSARIES, [found("base1-4", "Charizard", "4")])
    read = reading(name="Charizard", number="4", in_english=False, stamp="30th")

    assert ids(read) == []
    assert fake.calls == []


@pytest.mark.parametrize(
    "set_ids, expected",
    [
        (["base1", "cel25cc"], True),
        (["30th-c", "base1"], True),
        (["base1"], False),
        (["cel25cc", "30th-c"], False),
        # A new anniversary card has a stamp too, so it isn't the original.
        (["30th", "30th-c"], False),
    ],
)
def test_when_an_original_and_a_reprint_are_both_listed(set_ids, expected):
    matches = [{"set_id": set_id} for set_id in set_ids]

    assert identify.has_original_and_reprint(matches) is expected


@pytest.mark.parametrize(
    "read_as, listed_as",
    [
        ("Blaine's Quiz", "Blaine’s Quiz"),
        ("Blaine’s Quiz", "Blaine's Quiz"),
        ("Flabebe", "Flabébé"),
        ("Umbreon Star", "Umbreon ☆"),
        ("Umbreon ★", "Umbreon ☆"),
        ("Charizard δ", "Charizard δ"),
        ("Charizard Delta", "Charizard δ"),
        ("Nidoran♀", "Nidoran ♀"),
        ("MEWTWO-EX", "Mewtwo EX"),
        ("Boss's Orders", "Boss’s Orders (Ghetsis)"),
        ("Unown", "Unown [A]"),
    ],
)
def test_names_are_compared_loosely(tcgdex_has, read_as, listed_as):
    tcgdex_has([a_set("x", 100)], [found("x-7", listed_as, "7")])

    assert ids(reading(name=read_as, number="7")) == ["x-7"]


@pytest.mark.parametrize(
    "one, other",
    [("Nidoran♀", "Nidoran♂"), ("Charizard", "Charizard δ"), ("Mew", "Mew ex")],
)
def test_different_cards_keep_different_names(one, other):
    assert identify.name_key(one) != identify.name_key(other)


def test_only_cards_with_the_name_are_kept(tcgdex_has):
    tcgdex_has(
        [a_set("x", 100), a_set("y", 100)],
        [found("x-7", "Furret", "7"), found("y-7", "Sentret", "7")],
    )

    assert ids(reading(name="Furret", number="7")) == ["x-7"]


def test_one_search_fetches_every_card_with_the_number(tcgdex_has):
    fake = tcgdex_has([a_set("x", 100)], [found("x-7", "Furret", "7")])

    identify.find_matches(reading(name="Furret", number="007"))

    searches = [params for path, params in fake.calls if path == "cards"]
    assert searches == [
        {"localId": "eq:7|07|007", "set.id": ["neq:A1", "neq:P-A"]}
    ]  # no name and no page size, so nothing is left out


def test_the_set_size_then_the_set_code_break_ties(tcgdex_has):
    sets = [a_set("a", 50), a_set("b", 100, "BBB"), a_set("c", 100, "CCC")]
    tcgdex_has(sets, [found(f"{s}-7", "Furret", "7") for s in "abc"])
    read = reading(name="Furret", number="7", set_size="100", set_code="ccc")

    assert ids(read) == ["c-7", "b-7", "a-7"]


def test_the_set_code_is_only_looked_up_for_a_tie(tcgdex_has):
    fake = tcgdex_has(
        [a_set("a", 50), a_set("b", 100, "BBB")],
        [found("a-7", "Furret", "7"), found("b-7", "Furret", "7")],
    )
    read = reading(name="Furret", number="7", set_size="100", set_code="BBB")

    assert ids(read) == ["b-7", "a-7"]
    looked_up = {path for path in paths(fake) if path.startswith("sets/")}
    assert looked_up == {"sets/cel25cc", "sets/30th-c"}  # only the reprint sets


@pytest.mark.parametrize(
    "number, set_size",
    [("SWSH020", ""), ("RC1", "RC25"), ("7", "999")],
)
def test_a_set_size_that_does_not_match_rules_nothing_out(
    tcgdex_has, number, set_size
):
    tcgdex_has([a_set("g1", 83)], [found(f"g1-{number}", "Furret", number)])

    assert ids(reading(name="Furret", number=number, set_size=set_size)) == [
        f"g1-{number}"
    ]


@pytest.mark.parametrize(
    "changes",
    [
        {"name": "Missingno", "number": "7"},  # no card with that name
        {"name": "Furret", "number": ""},  # the number couldn't be read
        {"name": "", "number": "7"},
        {"name": "Furret", "number": "7", "is_pokemon_card": False},
    ],
)
def test_no_match_is_an_empty_list(tcgdex_has, changes):
    tcgdex_has([a_set("x", 100)], [found("x-7", "Furret", "7")])

    assert identify.find_matches(reading(**changes)) == []
