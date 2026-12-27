# Slabworthy

Slabworthy is a web app for tracking a Pokémon card collection: add cards from
the TCGdex catalog with their variant and condition, and see what they're worth
at TCGplayer market prices. A photo of a card's front is enough to find it. Each
card also has a centering check from phone photos and a three-question check of
its corners, edges and surface by eye. Together they give the highest grade left
open at PSA, Beckett and TAG, and an estimate of whether grading the card is
worth the fee. When a graded card comes back, you can enter the grade it really
got and see how often the app was right. Uploaded photos are never written to
disk.

**Live: <https://slabworthy-production.up.railway.app>** (the demo button needs
no sign up). In the demo, start with the "Things to try" list above the cards. It
needs no card of your own: a button uses our photos of one instead.

<img src="docs/demo-collection.jpg" width="320" alt="The demo collection on a phone-width screen">

## Stack

- Django 6.1 on Python 3.13, with templates, [Pico CSS](https://picocss.com) and
  [HTMX](https://htmx.org), and no custom JavaScript
- PostgreSQL in production, SQLite locally
- Gunicorn and WhiteNoise in Docker, hosted on Railway
- pytest, and GitHub Actions to run the tests and build the image

## Run it locally

```bash
conda create -n slabworthy python=3.13
conda activate slabworthy
pip install -r requirements.txt

cp .env.example .env
python -c "import secrets; print(secrets.token_urlsafe(50))"  # paste into .env as SECRET_KEY

python manage.py migrate
python manage.py load_sample_collection  # optional: needed for the demo button
# With a price key, this also spends 8 credits on graded prices for the demo.
python manage.py runserver
```

Then open <http://127.0.0.1:8000>.

## The daily price job

```bash
python manage.py update_prices
```

It asks TCGdex once for each card in anyone's collection and saves today's raw
price for every variant someone owns. Cards that already have today's prices are
skipped, so a second run is cheap. A card that fails doesn't stop the others; the
command exits with an error only if every card it tried failed, and stops itself
after an hour. It also brings the demo's sample checks and made-up grades up to
date, and refreshes the graded prices of the three sample checks and the sample
photo card once they're a week old (at most 8 credits a week). It never looks up
graded prices for any other card. On Railway it's meant to run once a day as a
cron service.

## Run the tests

```bash
pytest         # the APIs are faked; nothing touches the network
pytest --live  # also checks the real APIs still behave as the code expects
```

Graded prices need a free key from
[Pokémon Price Tracker](https://www.pokemonpricetracker.com/api) in `.env` as
`PRICE_TRACKER_API_KEY`. Naming a card from a photo needs a Claude API key as
`CARD_ID_API_KEY`. Everything else works without them.

## Naming a card from a photo

Claude only reads what's printed: the name, the number, the set size, the set
code and any 25th or 30th anniversary stamp. Anything it can't read is left
empty, never guessed. It never says which card it is. Our code finds that on
TCGdex ([`cards/identify.py`](cards/identify.py)), by rules that can be followed
and tested: every card with that number whose name matches, with the set size and
then the set code deciding the order. The matches are listed, and nothing is added
until you confirm one. The photo is sent upright, shrunk and without metadata,
and isn't kept.

### Why Sonnet rather than Haiku

I compared `claude-sonnet-5-6` and `claude-haiku-5-5` on the same 14 photos. Both
led to the right card every time, but Haiku misread the stamp on 4 of the 12
stamped cards, and Sonnet read all 12 right. The stamp is what tells a reprint
from its original, so I chose Sonnet, though it costs about 20 times as much
([`evaluation/notes.md`](evaluation/notes.md)).

### Reprints

The 25th and 30th anniversary reprints print the original card's number, so the
number can't tell them apart.

- A card that fits a set of new anniversary cards by name, number and set size is
  that card, whatever stamp was read.
- Otherwise a reprint with the same name is always listed: first if its stamp was
  read, and last, after the originals, if it wasn't.
- With no original found, only a reprint whose own stamp was read is offered.
  Without one the answer is that nothing matches, with what was read left in the
  search boxes to fix.

### Limits and cost

A photo costs about 1.2 cents to read. Each day, from midnight New York time, a
person gets 25 readings, a demo account 3, all demo accounts together 30, and the
whole site 100, so a day costs about $1.25 at most. A try is recorded before
Claude is called and counts even if it fails.

### How well it works

The best match was right on 14 of 14 building cards. The 15 held back cards
haven't been run yet, so that is not a test on unseen cards. All 14 are in
English, 12 are from one set and none is a reprint, which means the reprint rules
have only been tried on made-up readings.

## Is grading worth it?

A card's highest grade at a company is the lowest of two things: what its
measured centering allows, and what each flaw you say you can see allows. The
flaw rules are each company's own wording, kept in the database with their
source links. PSA also counts flaws, so two hold a card to an 8 and three to
a 7. A question left unanswered counts as clean. The
[grading guide](https://slabworthy-production.up.railway.app/guide/), open
without an account, shows every limit and rule the app goes by, from the same
database rows.

For each company the app works out the gain or loss against selling the card raw,
at that highest grade and at the next grade down:

    (graded price - raw price) x (1 - selling fee) - grading fee - share of shipping

The answer is the first of these that applies
([`cards/worth.py`](cards/worth.py), which has no database or network code):

| Answer | When |
|---|---|
| Can't say | The card isn't marked Near Mint, or has no raw price, no price at the highest grade, or no service level that will take it |
| Not worth it | It loses money even at the highest grade |
| Can't say | Either grade has no price or fewer than 3 sales, or there's no grade below |
| Too close to call | The gain or loss at the lower grade is within 10% of that grade's price |
| Worth it | It makes money even at the lower grade |
| Only if it gets a 10 (or the highest grade) | Everything else |

- The grading fee is the company's cheapest open service level that covers the
  card's price at the highest grade and accepts that many cards. Members-only
  levels are never picked.
- It starts from 1 card, $30 shipping for the whole order both ways and a 13.25%
  selling fee (eBay's for trading cards). Changing them costs no price lookup.
- Where a grade has no sales, the page shows what the card would have to sell for
  to break even: raw price + (grading fee + share of shipping) / (1 - selling
  fee), using the cheapest open level that takes a card worth that much.
- Companies are listed best first: by answer (Worth it, Only if, Too close, Not
  worth it, Can't say), then by the gain at the highest grade. "Can't say" is
  last because it tells the least.
- It's an estimate. A grader looks far closer than a phone photo or you can,
  and prices move.

## When the card comes back

A check with both sides has a row, "Back from grading? Add its grade". The grade
on the slab is saved beside what the app said at that moment: its highest grade
at that company, and whether the real one was the same, lower or higher. It's
worked out once, so changing a limit or a rule later never rewrites an old
result ([`cards/real_grade.py`](cards/real_grade.py)).

- A real grade is first rounded down to the nearest grade the app lists for that
  company, so a PSA 8.5 counts as an 8 and a Beckett 10 as a 9.5.
- The check is then kept as it was: new answers and new photos are refused until
  the grade is removed.
- [Graded cards](cards/templates/cards/graded_cards.html) counts how many came in
  no higher than the app allowed, and how many got exactly its highest grade,
  from your own cards only.

## Design choices worth asking about

- **Demo accounts.** Each visitor gets a private copy of one sample collection,
  so nothing they change affects the next person. Only a form post creates one,
  it has no password, and it needs no call to TCGdex. Limits are 5 an hour per
  address and 100 at once, and day-old accounts are deleted when a new one is
  made ([`cards/demo.py`](cards/demo.py)).
- **Trying the photo features with no card.** A demo account can use our front
  and back photos of one card. They go through the same code as an upload,
  including the real call to Claude and its limits. They're the only photos in
  the repo, copied from the pixels alone, and a test fails if any picture here
  holds metadata such as a location
  ([`cards/tests/test_pictures.py`](cards/tests/test_pictures.py)).
- **A demo of the grading answer that costs nothing per visitor.** Three sample
  cards come with a centering check whose numbers are made up, and tagged
    "Sample" where they show. `load_sample_collection` saves their
  graded prices, and demo accounts see those, with the date, however old. Four
  more cards have a made-up real grade, so Graded cards has something to show;
  their graded prices are never looked up.
- **Login limit behind a proxy.** On Railway every request arrives from the
  proxy, so limiting by the connecting address would lump all visitors together.
  The app reads `X-Real-IP`, which Railway's edge sets, and locks a username and
  address pair, so a stranger guessing passwords can't lock you out
  ([`cards/security.py`](cards/security.py)).
- **Spending 100 credits a day.** A graded price lookup costs 2, so one happens
  only when someone taps "Show graded prices" or "Get new prices", or for four
  sample cards in the daily job. Its answer is reused for a week (including "nothing found"), one answer
  serves every variant sharing a TCGplayer product, and demo accounts never cause
  one ([`cards/graded.py`](cards/graded.py)).
- **The right printing's price.** The price API's main figures cover one printing
  of a card, often 1st Edition on older cards. Reading them for an unlimited holo
  would overstate it several times over, so the printing is checked first. The
  API's smart price gives way to the median when it has low confidence or falls
  outside the range of the sales
  ([`cards/pricetracker.py`](cards/pricetracker.py)).
- **Latest price query.** Prices are kept as one snapshot per card, variant and
  day. The collection page picks the newest for every row with a subquery inside
  a single query, served by the unique index on those three columns, and sorting,
  filtering and totals all build on it
  ([`cards/queries.py`](cards/queries.py)). Snapshots are taken by the daily
  job, and when a card is added, its graded prices are looked up or the sample is
  reloaded. A day can still be missed, so each price shows its date.

---

Slabworthy isn't affiliated with The Pokémon Company, PSA, Beckett or TAG.
