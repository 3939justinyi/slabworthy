"""Is grading a card worth it, compared with selling it raw? The rules, on their own.

Everything is passed in: nothing here touches the database or the network. For
one company, judge() works out the gain or loss at the grade the centering
allows and at the next grade down, then gives one of five answers.

    gain = (graded price - raw price) x (1 - selling fee)
           - grading fee - this card's share of the shipping
"""

from dataclasses import dataclass, replace
from decimal import Decimal

FEW_SALES = 3  # a price from fewer sales than this isn't relied on
CLOSE = Decimal("0.10")  # of the lower grade's price

WORTH_IT = "Worth it"
ONLY_IF = "Only if it gets"  # followed by the grade, such as "a 10"
TOO_CLOSE = "Too close to call"
CANT_SAY = "Can't say"
NOT_WORTH_IT = "Not worth it"

# The order companies are listed in: the most encouraging answer first.
BEST_FIRST = [WORTH_IT, ONLY_IF, TOO_CLOSE, CANT_SAY, NOT_WORTH_IT]


@dataclass(frozen=True)
class Order:
    """What is being sent in, and what selling costs. These are the defaults."""

    cards: int = 1
    shipping: Decimal = Decimal("30")  # for the whole order, both ways
    selling_fee: Decimal = Decimal("13.25")  # percent: eBay's for trading cards


@dataclass(frozen=True)
class Graded:
    """One grade: what the card sells for in it, and what grading would gain."""

    grade: Decimal
    price: Decimal | None = None
    sales: int = 0
    gain: Decimal | None = None  # below zero is a loss

    @property
    def amount(self):
        """The gain or loss without its sign."""
        return None if self.gain is None else abs(self.gain)

    @property
    def few_sales(self):
        return self.sales < FEW_SALES


@dataclass(frozen=True)
class Verdict:
    company: str
    answer: str
    why: str = ""  # only for "Can't say"
    grades: tuple = ()  # the allowed grade, then the one below it
    level: object = None  # the GradingFee the sums use


def a_grade(grade):
    """"a 10" or "an 8.5"."""
    number = f"{grade.normalize():f}"
    return f"an {number}" if number.startswith("8") else f"a {number}"


def gain(price, raw_price, fee, order):
    """What grading makes over selling raw, if the card sells for price."""
    kept = 1 - order.selling_fee / 100
    return (price - raw_price) * kept - fee - order.shipping / order.cards


def cheapest_level(fees, company, price, cards):
    """The company's cheapest service level for a card worth price, or None.

    It must be open, not for members only, cover the price and accept an order
    of this many cards.
    """
    fits = [
        level
        for level in fees
        if level.company == company
        and level.is_open
        and not level.members_only
        and level.minimum_cards <= cards
        and (level.max_card_value is None or price <= level.max_card_value)
    ]
    return min(fits, key=lambda level: level.fee, default=None)


def judge(company, grades, *, raw_price, near_mint, fees, order):
    """A company's Verdict.

    grades holds the Graded for the allowed grade, then for the next one down if
    there is one. It's empty if the centering is below every grade listed.
    """
    level = None
    # The sums need a Near Mint card, its raw price and the allowed grade's.
    if near_mint and raw_price is not None and grades and grades[0].price is not None:
        level = cheapest_level(fees, company, grades[0].price, order.cards)
    if level:
        grades = tuple(
            graded
            if graded.price is None
            else replace(graded, gain=gain(graded.price, raw_price, level.fee, order))
            for graded in grades
        )
    answer, why = _answer(grades, level, raw_price, near_mint, order)
    return Verdict(company, answer, why, grades, level)


def _answer(grades, level, raw_price, near_mint, order):
    """(answer, why). The order of these checks is part of the rules."""
    if not near_mint:
        return CANT_SAY, (
            "This card isn't marked Near Mint, and the raw price is for Near Mint."
        )
    if raw_price is None:
        return CANT_SAY, "There's no raw price for this card."
    if not grades:
        return CANT_SAY, "The centering is below the lowest grade checked here."
    allowed = grades[0]
    if allowed.price is None:
        return CANT_SAY, f"No sales were found for {a_grade(allowed.grade)}."
    if level is None:
        return CANT_SAY, (
            f"No open service level takes a card worth ${allowed.price:,.2f} "
            f"in an order of {order.cards}."
        )
    if allowed.gain < 0:
        return NOT_WORTH_IT, ""
    if len(grades) < 2:
        return CANT_SAY, "There's no lower grade to compare with."
    lower = grades[1]
    if lower.price is None:
        return CANT_SAY, f"No sales were found for {a_grade(lower.grade)}."
    if allowed.few_sales or lower.few_sales:
        return CANT_SAY, f"A price here rests on fewer than {FEW_SALES} sales."
    if abs(lower.gain) <= lower.price * CLOSE:
        return TOO_CLOSE, ""
    if lower.gain > 0:
        return WORTH_IT, ""
    return f"{ONLY_IF} {a_grade(allowed.grade)}", ""


def best_first(verdicts):
    """By answer, then by the gain at the allowed grade, biggest first."""

    def place(verdict):
        answer = ONLY_IF if verdict.answer.startswith(ONLY_IF) else verdict.answer
        made = verdict.grades[0].gain if verdict.grades else None
        return BEST_FIRST.index(answer), made is None, -(made or 0)

    return sorted(verdicts, key=place)
