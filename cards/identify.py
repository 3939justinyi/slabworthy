"""Find the card on TCGdex from what was read off it.

Claude reads (cards/claude.py) and this decides which card it is, by rules that
can be followed and tested. Nothing here touches the database.
"""

import re
import unicodedata

from . import tcgdex

# For each anniversary stamp: the set of new cards, and the set of reprints.
ANNIVERSARY_SETS = {"25th": ("cel25", "cel25cc"), "30th": ("30th", "30th-c")}
# Reprints print the original card's number, so TCGdex's numbers for them mean
# nothing in a search by the number on the card.
REPRINT_SETS = {reprint for _, reprint in ANNIVERSARY_SETS.values()}

# Symbols in card names, as words, so a name matches however it was typed.
SYMBOL_WORDS = {
    "♀": "female",
    "♂": "male",
    "☆": "star",
    "★": "star",
    "δ": "delta",
    "◇": "prismstar",
    "♢": "prismstar",
}


def name_key(name):
    """A card's name with everything that varies between spellings taken out.

    Accents, capitals, spaces, punctuation (both apostrophes) and anything in
    brackets, such as "(Professor Oak)", don't count.
    """
    name = re.sub(r"\(.*?\)", "", name)
    name = unicodedata.normalize("NFKD", name).casefold()
    for symbol, word in SYMBOL_WORDS.items():
        name = name.replace(symbol, word)
    # Accents are now separate marks, which aren't letters, so they drop out too.
    return "".join(character for character in name if character.isalnum())


def find_matches(reading):
    """The cards this could be, best first. Empty if there are none.

    reading is a claude.CardReading. Each match is a dict like the ones
    tcgdex.search_cards returns.
    """
    wanted = name_key(reading.name)
    if not reading.is_pokemon_card or not wanted:
        return []

    matches = []
    if reading.number.strip():
        matches = [
            card
            for card in tcgdex.cards_with_number(reading.number.strip())
            if card["set_id"] not in REPRINT_SETS and name_key(card["name"]) == wanted
        ]
    matches = _best_first(matches, reading)

    if reading.stamp in ANNIVERSARY_SETS:
        main_set, reprint_set = ANNIVERSARY_SETS[reading.stamp]
        new_cards = [
            card
            for card in matches
            if card["set_id"] == main_set and _size_fits(card, reading)
        ]
        if new_cards:
            others = [card for card in matches if card not in new_cards]
            matches = new_cards + others
        else:
            matches = _reprints(reprint_set, wanted) + matches
    return matches


def _size_fits(card, reading):
    """Whether the number after the slash is the size of the card's set."""
    official = tcgdex.sets_by_id().get(card["set_id"], {}).get("cardCount", {})
    return reading.set_size.strip().lstrip("0") == str(official.get("official"))


def _code_fits(card, reading):
    """Whether the set code in the corner is the code of the card's set."""
    record = tcgdex.get_set(card["set_id"])
    codes = [(record.get("abbreviation") or {}).get("official"), record.get("tcgOnline")]
    return reading.set_code.strip().casefold() in [c.casefold() for c in codes if c]


def _best_first(matches, reading):
    """Cards whose set size fits come first, then by set code among equals.

    Neither ever removes a card: some cards print no set size, and some print
    one that isn't their set's.
    """
    fitting = [card for card in matches if _size_fits(card, reading)]
    others = [card for card in matches if card not in fitting]
    ordered = []
    for group in (fitting, others):
        # A set code costs a request per set, so it's only looked up for ties.
        if len(group) > 1 and reading.set_code.strip():
            group = sorted(group, key=lambda card: not _code_fits(card, reading))
        ordered += group
    return ordered


def _reprints(set_id, wanted):
    """The cards with this name in a set of reprints."""
    record = tcgdex.get_set(set_id)
    return [
        {
            "id": card["id"],
            "name": card["name"],
            "number": card["localId"],
            "set_id": set_id,
            "set_name": record["name"],
            "image": card.get("image", ""),
        }
        for card in record["cards"]
        if name_key(card["name"]) == wanted
    ]
