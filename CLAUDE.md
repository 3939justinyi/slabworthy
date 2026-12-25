# Slabworthy

A Django web app for tracking a Pokémon card collection. Later it will check a
card's centering from phone photos and decide whether grading with PSA, Beckett
or TAG is worth the fee.

## How to work

This is a portfolio project and the owner needs to be able to explain every file.

- Work in small steps.
- For each new file, say in two or three sentences what it does and why it exists.
- Build only what the current task asks for.

## Stack

- Django 6.1 on Python 3.13, from the `slabworthy` conda env
- PostgreSQL in production, SQLite on the laptop
- Django templates with Pico CSS and HTMX. No custom JavaScript
- Docker for packaging, Railway for hosting, GitHub Actions for CI
- Pillow, OpenCV (headless) and numpy for the centering check

## Rules

- Secrets, the database URL and the allowed host names come from environment
  variables. Locally they live in `.env`, which git ignores.
- Pin every package in `requirements.txt`, including indirect dependencies.
- Serve the app with gunicorn and static files with WhiteNoise.
- Never save uploaded files to disk.
- **Ask before adding any package.** Approved so far: Django, gunicorn,
  WhiteNoise, psycopg (with its `binary` extra), dj-database-url, python-dotenv,
  pytest, pytest-django, requests, django-axes, Pillow, opencv-python-headless,
  numpy.

## Layout

- `config/`: project settings, root URLs, WSGI entry point
- `cards/`: the only app; tests are in `cards/tests/`
- `cards/queries.py`: every read of a user's collection
- `cards/collection.py`: every change to a user's collection
- `cards/demo.py`: sample collection and demo accounts. Load or refresh it with
  `python manage.py load_sample_collection`, which also saves graded prices for
  the three cards in `SAMPLE_CHECKS` (6 credits if they're over 7 days old)
- `python manage.py update_prices`: the daily job. Saves today's raw price for
  every owned variant of every card in any collection, and refreshes the graded
  prices of the `SAMPLE_CHECKS` cards when a week old. It never looks up graded
  prices for any other card, and stops itself after an hour
- `cards/tcgdex.py`: the only code that calls TCGdex. Tests must never reach the
  network (`cards/tests/conftest.py` blocks it)
- `cards/pricetracker.py`: the only code that calls Pokémon Price Tracker, for
  graded prices. A lookup costs 2 of 100 credits a day
- `cards/graded.py`: decides when a graded price lookup is worth making. Saved
  prices are reused for 7 days. Demo accounts never cause one, and see saved
  prices of any age
- `cards/worth.py`: the rules for whether grading is worth it. No database or
  network code
- `cards/centering.py`: measures border widths from the bytes of one photo.
  It has to be told if the photo shows a back (`side="back"`).
  No models or Django. `python manage.py check_centering PHOTO...`, with
  `--side back` for backs, saves annotated copies to `centering_debug/`, which
  git ignores. Development photos are in `centering_debug/originals/`, with hand-placed corners in
  `outlines.json` for cards the check can't find yet
- `cards/photo_rules.py`: the photo instructions shown on the check page and
  the upload limits. Change the rules only here
- `cards/photo_check.py`: measures one uploaded photo and draws the lines on
  it, all in memory
- `cards/grading.py`: the highest grade a card's centering allows at each
  company. The limits and fees are the `CenteringStandard` and `GradingFee`
  models, edited in the admin
- `evaluation/cards.csv`: the 29 physical cards for judging the centering check,
  with whether each is in a sleeve. Sleeved cards are tested on fronts only. `photos.csv` beside it names
  their phone photos and which way each card's top points, and `sides.py` uses
  that to match the check's sides to the real ones. `python manage.py split_evaluation_cards` splits them once,
  with a fixed seed and sleeved cards drawn separately, into 14 for building and
  15 held back (`evaluation/split.csv`). Never tune on the held-back 15.
  `evaluation/notes.md` lists images that must never be used for an accuracy
  number
- `evaluation/measure_borders.py`: the window for measuring the cards' borders
  by hand from the scans, saved to `evaluation/measurements.csv`, or with
  `--backs` to `evaluation/measurements_back.csv`. It's the answer
  key for the accuracy test, so it must never use `cards/centering.py`.
  `measurements.py` beside it holds what gets recorded
- `python manage.py evaluate_centering`: runs the building cards' front photos
  through the upload page's code and compares the ratios with the hand
  measurements, saved to `evaluation/results_build.csv`. `--side back` does the
  unsleeved backs, saved to `evaluation/results_back_build.csv`. Never pass
  `--held-back`, or check a held-back photo any other way, until the owner says so
- `evaluation/notes.md`: dated results of the centering check on real photos

## Deployment (Railway)

Built from the `Dockerfile`. Two settings live in the Railway dashboard, because
`railway.json` is deprecated:

- Pre-deploy command: `python manage.py migrate --noinput`
- Healthcheck path: `/healthz/`

`python manage.py update_prices` is meant to run once a day as a separate cron
service, with the same variables. Its schedule is set in the dashboard.

Variables to set: `SECRET_KEY`, `DATABASE_URL` (`${{Postgres.DATABASE_URL}}`),
and `PRICE_TRACKER_API_KEY` for graded prices (the app runs without it).
Railway provides `PORT` and `RAILWAY_PUBLIC_DOMAIN`.

## Commands

    pip install -r requirements.txt
    cp .env.example .env          # first time only, then set SECRET_KEY
    python manage.py migrate
    python manage.py runserver
    pytest
    pytest --live                 # also check the real APIs; costs 2 price credits
    docker build -t slabworthy .
    docker run --rm -p 8000:8000 --env-file .env slabworthy
