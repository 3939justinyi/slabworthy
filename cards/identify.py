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
NEW_SETS = {new for new, _ in ANNIVERSARY_SETS.values()}

# A promo's set code run into its number, such as "SVPEN045" or "MEP012".
GLUED_CODE = re.compile(r"(SVP|MEP)(?:EN)?(?=\d)", re.IGNORECASE)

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
    round or square brackets don't count. TCGdex adds "(Professor Oak)" and
    "Unown [A]" to names the cards don't print that way.
    """
    name = re.sub(r"\(.*?\)|\[.*?\]", "", name)
    name = unicodedata.normalize("NFKD", name).casefold()
    for symbol, word in SYMBOL_WORDS.items():
        name = name.replace(symbol, word)
    # Accents are now separate marks, which aren't letters, so they drop out too.
    return "".join(character for character in name if character.isalnum())


def number_and_code(reading):
    """The number on its own and the set code, even if the code came in front.

    "SVP EN 045" is number 045 of SVP.
    """
    words = reading.number.split()
    if not words:
        return "", reading.set_code.strip()
    number, code = words[-1], words[0] if len(words) > 1 else ""
    glued = GLUED_CODE.match(number)
    if glued:
        number, code = number[glued.end() :], glued[1]
    return number, reading.set_code.strip() or code


def find_matches(reading):
    """The cards this could be, best first. Empty if there are none.

    reading is a claude.CardReading. Each match is a dict like the ones
    tcgdex.search_cards returns.
    """
    wanted = name_key(reading.name)
    # TCGdex's English cards are all we have, so another language matches none.
    if not reading.is_pokemon_card or not reading.in_english or not wanted:
        return []
    number, set_code = number_and_code(reading)
    reading = reading.model_copy(update={"number": number, "set_code": set_code})

    matches = []
    if number:
        matches = [
            card
            for card in tcgdex.cards_with_number(number)
            if card["set_id"] not in REPRINT_SETS and name_key(card["name"]) == wanted
        ]
    matches = _best_first(matches, reading)

    # A card that fits a set of new anniversary cards by name, number and set
    # size is that card, whichever stamp was read, if any.
    new_cards = [
        card
        for card in matches
        if card["set_id"] in NEW_SETS and _size_fits(card, reading)
    ]
    if new_cards:
        return new_cards + [card for card in matches if card not in new_cards]

    # Otherwise it may be a reprint. The stamp can be missed or misread, so both
    # sets are always looked in: a matching stamp puts its reprint first.
    first, last = [], []
    for stamp, (_, reprint_set) in ANNIVERSARY_SETS.items():
        group = first if reading.stamp == stamp else last
        group += _reprints(reprint_set, wanted)
    # With no original to list it after, a reprint whose stamp wasn't read would
    # be the best match on its name alone, so then there's no match.
    if not first and not matches:
        return []
    return first + matches + last


def has_original_and_reprint(matches):
    """Whether the list holds both a reprint and a card without its stamp."""
    set_ids = {card["set_id"] for card in matches}
    return bool(set_ids & REPRINT_SETS) and bool(set_ids - REPRINT_SETS - NEW_SETS)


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
