# Slabworthy

Slabworthy is a web app for tracking a Pokémon card collection: add cards from
the TCGdex catalog with their variant and condition, and see what they're worth
at TCGplayer market prices. Each card also has a centering check from phone
photos, which are never written to disk, and shows the highest grade that
centering allows at PSA, Beckett and TAG, with what the card has sold for in that
grade and the one below. Using this to decide whether grading is worth the fee is
coming next.

**Live: <https://slabworthy-production.up.railway.app>** (the demo button needs
no sign up)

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
python manage.py runserver
```

Then open <http://127.0.0.1:8000>.

## Run the tests

```bash
pytest         # the APIs are faked; nothing touches the network
pytest --live  # also checks the real APIs still behave as the code expects
```

Graded prices need a free key from
[Pokémon Price Tracker](https://www.pokemonpricetracker.com/api) in `.env` as
`PRICE_TRACKER_API_KEY`. Everything else works without it.

## Design choices worth asking about

- **Demo accounts.** Each visitor gets a private copy of one sample collection,
  so nothing they change affects the next person. Only a form post creates one,
  it has no password, and it needs no call to TCGdex. Limits are 5 an hour per
  address and 100 at once, and day-old accounts are deleted when a new one is
  made ([`cards/demo.py`](cards/demo.py)).
- **Login limit behind a proxy.** On Railway every request arrives from the
  proxy, so limiting by the connecting address would lump all visitors together.
  The app reads `X-Real-IP`, which Railway's edge sets, and locks a username and
  address pair, so a stranger guessing passwords can't lock you out
  ([`cards/security.py`](cards/security.py)).
- **Spending 100 credits a day.** A graded price lookup costs 2, so one happens
  only when someone taps the button, its answer is reused for a week (including
  "nothing found"), one answer serves every variant sharing a TCGplayer product,
  and demo accounts never cause one ([`cards/graded.py`](cards/graded.py)).
- **The right printing's price.** The price API's main figures cover one printing
  of a card, often 1st Edition on older cards. Reading them for an unlimited holo
  would overstate it several times over, so the printing is checked first
  ([`cards/pricetracker.py`](cards/pricetracker.py)).
- **Latest price query.** Prices are kept as one snapshot per card, variant and
  day. The collection page picks the newest for every row with a subquery inside
  a single query, served by the unique index on those three columns, and sorting,
  filtering and totals all build on it
  ([`cards/queries.py`](cards/queries.py)). Snapshots are only taken when a card
  is added or the sample is reloaded, so each price shows its date.

---

Slabworthy isn't affiliated with The Pokémon Company, PSA, Beckett or TAG.
