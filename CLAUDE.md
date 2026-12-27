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
- The Figtree font. It, Pico and HTMX load from jsDelivr, each pinned to a
  version with an integrity hash
- Docker for packaging, Railway for hosting, GitHub Actions for CI
- Pillow, OpenCV (headless) and numpy for the centering check
- The `anthropic` package (Claude API) to read what's printed on a card

## Rules

- Secrets, the database URL and the allowed host names come from environment
  variables. Locally they live in `.env`, which git ignores.
- Pin every package in `requirements.txt`, including indirect dependencies.
- Serve the app with gunicorn and static files with WhiteNoise.
- Never save uploaded files to disk.
- **Ask before adding any package.** Approved so far: Django, gunicorn,
  WhiteNoise, psycopg (with its `binary` extra), dj-database-url, python-dotenv,
  pytest, pytest-django, requests, django-axes, Pillow, opencv-python-headless,
  numpy, anthropic.

## Layout

- `config/`: project settings, root URLs, WSGI entry point
- `cards/`: the only app; tests are in `cards/tests/`
- `cards/static/cards/slabworthy.css`: every style. It starts with the list of
  colors, each with a light and a dark value, and points Pico's color variables
  at it. Nothing below the list writes a color of its own (a test checks), so a
  new color goes in the list. The design it follows is kept outside the repo
- `cards/templates/base.html`: the header, and on phones the bottom bar, which
  is the same links moved by CSS: Collection, Add card and Guide (they're in
  `_nav.html`, which It came back shows under a header of its own). Logged out
  there's no bar, and the header has the Guide link. The check page has a header of its own, with a back button to the card, and
  shows no site header, bottom bar or demo notice.
  Icons are in `templates/icons/` as `.html`, because `test_pictures.py` refuses
  `.svg` files
- `templates/404.html` and `500.html`: our Not Found and Server Error pages,
  shown when `DEBUG` is off. `500.html` has to work with the database down, so it
  stands alone: no `base.html`, session or query, and no context, so it follows
  the phone's light or dark setting. It shares `_stylesheets.html` with
  `base.html`, where Pico's and the font's versions are pinned
- `cards/look.py`: light or dark mode, and My Collection's view, each in a
  cookie. Until the header's button is used the page follows the phone: both
  buttons are sent and CSS shows one. The check page and Add Card have no
  button, because reloading would clear the photos or a photo's matches
- My Collection: the total, a bar for the three entries worth the most (only
  with four or more priced), then the cards as a Binder (nine pockets a page,
  the default) or a List (all on one page). The search form holds the view, sort
  and filters, so they're all in the URL; the page number isn't in it, so any
  change goes back to page 1. Empty pockets on the last page are card-shaped, so
  pages are about the same height. The third name under the value bar shares a
  box with "more entries", and is cut only when it would run into it. A price
  sticker's "each" drops to a second line when it doesn't fit. HTMX only honors
  the first trigger named for an event, so `hx-trigger` has one per event. A
  quantity shows only above 1, and a card's price date only when it's older than
  the one at the top. "See how your 4 graded cards did" is under the price
  date once there's a real grade, for one more query
- A card worth grading has a note in both views, and in the binder a mint edge
  and the note in place of its set. `graded.add_grading_notes` judges each shown
  entry by its newest check with both sides and the graded prices saved for that
  card and variant, with the same code and default numbers as the card's page,
  and goes by the company that page lists first. Only "Worth it" and "Only if it
  gets" make a note. No note when the graded prices are over 30 days old, and
  opening the collection never looks anything up. It takes five queries however
  many entries there are. When that newest full check has a real grade, both
  views and the card's page say "Graded PSA 9" instead, the binder has no mint
  edge, and the card's page calls its price raw
- A check's result is one block (`cards/_result.html`): what the centering
  allows at PSA, with PSA's reason when it's held back, then the other
  companies; a ruler for each ratio; the self check; the answer panel; each
  company's numbers and the order form, folded (`cards/_grading.html`); and the
  label. The heading and rulers are about centering only. A ruler's
  blocks are PSA's limits from `CenteringStandard`, and grades with one limit
  share a block. Front rulers run from 50/50 to 75/25 and back ones to 100/0.
  A Trainer or Energy front has no blocks top to bottom and says so. A check with
  one side shows its two rulers only. With a real grade, "What you saw" and
  "What it really got" take the place of the self check and the answer
- A card's page: the picture beside its name, set, condition, copies and price,
  then "Check this card", "Past checks", and Edit and Remove last. Under the
  price is the note My Collection shows (`cards/_card_note.html`), which jumps to
  the answer it's from. A tap on that page's self check or price buttons swaps
  the note too, told apart from the check page by `HX-Current-URL`. The newest
  check is shown in full and each older one folded to a line, with its PSA grade
  after the self check; if the newest has one side only, the newest full one is
  left open. Each check
  with both sides ends with "Back from grading? Add its grade" (never on the
  check page); a graded one is folded to "Graded PSA 9"
- The grade a card really got: one `RealGrade` a check with both sides, also
  in the admin. It keeps what the app said when it was saved (highest and lowest
  grade, and same, lower or higher), worked out again only if a different grade
  is saved. `cards/real_grade.py` holds those rules and the sentence, with no
  database code: a real grade rounds down to a grade the app lists
- It came back (`/collection/<pk>/came-back/<visit>/`): only for the owner of a
  check with both sides. A tap on a company or grade swaps the slab and buttons
  with HTMX and saves nothing. Graded cards (`/graded-cards/`) and the panel
  under that form (the newest four) count only the signed in person's cards
- A graded check is kept as it was: photos, self check taps and price buttons
  for it are refused, without measuring or looking anything up, until the grade
  is removed. Its label can still be changed
- When "Can't say" is for lack of sales, the panel names the company and grade
  and the price it would have to sell for to break even
- The self check (`cards/_self_check.html`): corners, edges and surface, asked
  once a check has both sides, sample checks too. Each tap posts that check's
  form, saves the answers on `CenteringCheck` and swaps the answer panel. It
  never looks anything up: a lookup already saved every grade we list. An
  unanswered question counts as clean. It sends the order form's numbers along,
  so a tap doesn't undo a Recalculate
- A card's highest grade at a company is the lowest of what its centering allows
  and what each picked flaw allows (`FlawRule`, edited in the admin; no best
  grade means below the lowest we list). PSA also counts flaws: two hold a card
  to an 8 and three to a 7 (`PSA_FLAWS_ALLOWED` in `grading.py`). The answer,
  each company's numbers and the notes all use this grade, and the reason kept
  is the one that holds that company lowest
- The answer panel starts with each company's highest grade ("if the rest is
  clean" until all three are answered) and why PSA's. Then the first company's
  answer, in the words My Collection's notes use, and one sentence why. "Not
  worth grading" alone means all three lose; if another company is "Can't say",
  the ones that lose are named, and the sentence ends with who can't say. With
  graded prices from the last
  30 days it shows without a tap, so the page and the note agree; over a week old
  they also get "Get new prices". With none, or older, there's "Show graded
  prices". Only those two buttons may spend credits: opening a page and
  Recalculate never look anything up. Demo accounts see saved prices of any age
  and get no "Get new prices"
- The check page: the photo rules, folded unless the user has no saved check of
  their own (sample ones don't count), then each side, the result block under
  both photos and the label last. A measured photo comes back straightened with
  3 mm of paper around it, its four widths beside it; a refused one comes back
  as it was taken. With one side measured the result is that side's two rulers
- Photo buttons (`cards/_photo_input.html`, on the check page and Add Card): the
  real file input is hidden from sight but still takes focus, and its label is
  the button. The input, its label and `.upload-failed` have to stay siblings
- The grading guide (`/guide/`, open to anyone): a centering table with a row for
  every grade a company goes by (Beckett's 9.5 goes in the 10 row), then what each
  flaw allows, with why folded. It's dated by the oldest check in either table.
  `cards/guide.py`
  builds it from the `CenteringStandard` and `FlawRule` rows, so no rule is
  typed twice; the pictures are `icons/flaw_*.html`, colored by the list in the
  stylesheet. The landing page and the answer panel ("See what each grade
  needs") link to it
- `cards/result.py`: the words and ruler widths of a result, from ratios, grades
  and verdicts already worked out. No database code, and it judges nothing
- `cards/queries.py`: every read of a user's collection
- `cards/collection.py`: every change to a user's collection
- `cards/demo.py`: sample collection and demo accounts. Load or refresh it with
  `python manage.py load_sample_collection`, which also saves graded prices for
  the three cards in `SAMPLE_CHECKS` and for `PHOTO_CARD` (8 credits if they're
  over 7 days old). `SAMPLE_GRADES` gives four more cards a check, clean answers
  and a made-up real grade. Their graded prices are never looked up, and they're
  left out of "Is grading worth it?" in Things to try. `sync_sample_checks` saves
  both lists, using only the database, and demo copies get the grades too
- `cards/sample_photos/`: upright front and back photos of building card 62
  (Zamazenta, `PHOTO_CARD`), 1400 pixels wide. In a demo, Add Card and that
  card's check page have a button that posts `sample` instead of a file, and the
  photo then goes through everything an upload does, limits included. **These are
  the only photos that may be committed.** The repo is public, so a picture must
  be made from pixels alone; `cards/tests/test_pictures.py` fails if any picture
  in the repo holds metadata
- A demo's My Collection has a "Things to try" list between the value bar and
  the search box
- `python manage.py update_prices`: the daily job. Saves today's raw price for
  every owned variant of every card in any collection, syncs the sample checks and
  grades, and refreshes the graded prices of the `SAMPLE_CHECKS` cards and
  `PHOTO_CARD` when a week old. It never
  looks up graded prices for any other card, and stops itself after an hour
- `cards/tcgdex.py`: the only code that calls TCGdex. Tests must never reach the
  network (`cards/tests/conftest.py` blocks it, for `requests` and for the
  `httpx2` library under `anthropic`, and empties the API keys)
- `cards/pricetracker.py`: the only code that calls Pokémon Price Tracker, for
  graded prices. A lookup costs 2 of 100 credits a day
- `cards/graded.py`: the grading answers, for the two buttons (`estimate`), a
  page as it opens (`shown_unasked`), Recalculate (`recalculate`) and My
  Collection's notes (`add_grading_notes`), all judged by one function. Only
  `estimate` may look anything up: saved prices are reused for 7 days, and demo
  accounts never cause a lookup
- `cards/worth.py`: the rules for whether grading is worth it. No database or
  network code
- `cards/claude.py`: the only code that calls Claude. It reads what's printed on
  a front photo (name, number, set size, set code, 25th or 30th stamp), and
  what it can't read is empty, never guessed. Claude never picks the card. The
  default model is `claude-sonnet-5-6`. The key is `CARD_ID_API_KEY`, never
  `ANTHROPIC_API_KEY`. The photo is sent upright, shrunk and without metadata.
  Preparing it takes turns with the centering check (the lock in
  `photo_check.py`); the call to Claude doesn't. Its errors are safe to show on
  a page
- `cards/identify.py`: finds the card on TCGdex from a reading, best match first.
  Every card with the number, kept if the name matches loosely (brackets don't
  count); set size, then set code, only order them. A card in another language
  matches nothing. A card that fits `cel25` or `30th` by name, number and set
  size comes first, whatever the stamp. For any other card, a card of the same
  name in `cel25cc` or `30th-c` is always listed, because reprints print the
  original's number: first if the stamp matches, otherwise last. With no
  original found and no reprint matching the stamp, there's no match
- `cards/readings.py`: the daily limits on reading photos (25 a person, 3 a demo
  account, 30 for all demo accounts together, 100 for the site, from midnight New
  York time). Every try is saved as a `PhotoReading` before Claude is called, and
  the row outlives its user, so it records `is_demo` itself. The admin shows each
  one's cost. The photo is never saved
- The top of Add Card takes a front photo (`card_from_photo` in `views.py`) and
  lists the matches as links to the usual add page, so nothing is added without
  a confirmation. It's hidden without `CARD_ID_API_KEY`
- `cards/centering.py`: measures border widths from the bytes of one photo.
  It has to be told if the photo shows a back (`side="back"`).
  No models or Django. `python manage.py check_centering PHOTO...`, with
  `--side back` for backs, saves annotated copies to `centering_debug/`, which
  git ignores. Development photos are in `centering_debug/originals/`, with hand-placed corners in
  `outlines.json` for cards the check can't find yet
- `cards/photo_rules.py`: the photo instructions shown on the check page and
  the upload limits. Change the rules only here
- `cards/photo_check.py`: measures one uploaded photo and draws the lines on
  it, and on a straightened copy of the card for the check page, all in memory
- `cards/grading.py`: the highest grade a card can get at each company, from its
  centering and then its flaws. The limits, flaw rules and fees are the
  `CenteringStandard`, `FlawRule` and `GradingFee` models, edited in the admin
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
- `evaluation/photo_sets.py`: the two sets of phone photos, in
  `~/Desktop/Pokemon`. `first` is listed in `photos.csv`. `night` is the 22
  unsleeved cards, listed from its file names' order (number order, front then
  back, all upright), and stops unless there are exactly 44 JPEGs. Both
  evaluation commands take `--set night`, and their night results have `night_`
  in the file name
- `python manage.py evaluate_identification --model MODEL`: names the building
  cards from their front photos and compares with `tcgdex_id` in `cards.csv`,
  saved to `evaluation/results_identify_build_MODEL.csv`. Each run costs money
  (about 17 cents with `claude-sonnet-5-6`, the default, and 1 cent with
  `claude-haiku-5-5`). The same rule on `--held-back` applies
- `python manage.py evaluation_report`: the whole report, with errors, the range
  that covers 90% of them, grade agreement and naming, sleeved cards apart. On
  the building cards it checks centering and reads the saved naming results, so
  it's free. `--held-back` is the final test: both sets, naming included (about
  32 cents), run once and saved to `evaluation/report_held_back.txt`. Its rules
  are in `evaluation/notes.md`. **Never run it until the owner says so**
- `evaluation/notes.md`: dated results of the centering check and the card
  naming on real photos

## Deployment (Railway)

Built from the `Dockerfile`. Two settings live in the Railway dashboard, because
`railway.json` is deprecated:

- Pre-deploy command: `python manage.py migrate --noinput`
- Healthcheck path: `/healthz/`

`python manage.py update_prices` is meant to run once a day as a separate cron
service, with the same variables. Its schedule is set in the dashboard.

Variables to set: `SECRET_KEY`, `DATABASE_URL` (`${{Postgres.DATABASE_URL}}`),
`PRICE_TRACKER_API_KEY` for graded prices and `CARD_ID_API_KEY` for naming a
card from its photo (the app runs without either).
Railway provides `PORT` and `RAILWAY_PUBLIC_DOMAIN`.

## Commands

    pip install -r requirements.txt
    cp .env.example .env          # first time only, then set SECRET_KEY
    python manage.py migrate
    python manage.py runserver
    pytest
    pytest --live                 # also check the real APIs; costs 2 price credits
                                  # and one Claude call (about a cent)
    docker build -t slabworthy .
    docker run --rm -p 8000:8000 --env-file .env slabworthy
