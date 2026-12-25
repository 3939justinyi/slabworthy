"""Checks the real TCGdex. Skipped unless you run: pytest --live"""

import pytest

from cards import tcgdex


def raw_search(**params):
    return tcgdex._get("cards", params)


@pytest.mark.live
def test_tcgdex_still_behaves_as_the_search_code_expects(request):
    if not request.config.getoption("--live"):
        pytest.skip("needs --live")

    # Quirk 1: a lone number matches nothing; two or more values match exactly.
    assert raw_search(localId="eq:4") == [], "eq: now works with one number"
    numbers = {card["localId"] for card in raw_search(localId="eq:4|04|004")}
    assert numbers == {"4", "004"}
    assert {c["localId"] for c in raw_search(localId="eq:136|136")} == {"136"}

    # Quirk 2: eq: is case-sensitive.
    assert raw_search(localId="eq:tg05|tg05") == [], "eq: now ignores case"
    assert tcgdex.search_cards(number="tg05")

    # Quirk 3: repeating neq: excludes every Pocket set and still fills a page.
    pocket = set(tcgdex._pocket_set_ids())
    assert "A1" in pocket
    results = tcgdex.search_cards(name="pikachu")
    assert len(results) == tcgdex.MAX_RESULTS
    assert not [c for c in results if c["id"].rsplit("-", 1)[0] in pocket]
    # Genetic Apex is the first Pocket set, so nothing should come back.
    assert tcgdex.search_cards(set_name="Genetic Apex") == []

    # What naming a card from a photo leans on (cards/identify.py).
    base_set = tcgdex.cards_with_number("4")
    assert "base1-4" in [card["id"] for card in base_set]
    assert len(base_set) > tcgdex.MAX_RESULTS, "one search no longer gets them all"
    assert tcgdex.sets_by_id()["base1"]["cardCount"]["official"] == 102
    assert tcgdex.get_set("30th")["abbreviation"]["official"] == "30C"
    # Both reprint sets number their Charizard their own way, not 4.
    for set_id, number in (("cel25cc", "CC002"), ("30th-c", "001")):
        cards = tcgdex.get_set(set_id)["cards"]
        assert [c["localId"] for c in cards if c["name"] == "Charizard"] == [number]
