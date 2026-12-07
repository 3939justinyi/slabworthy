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
