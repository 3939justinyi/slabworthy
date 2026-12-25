import time

from django.core.management.base import BaseCommand, CommandError

from cards import demo, graded, pricetracker, queries, tcgdex

ATTEMPTS = 4


def fetch(tcgdex_id):
    """One card from TCGdex, retrying because it sometimes answers 503."""
    for attempt in range(1, ATTEMPTS + 1):
        try:
            return tcgdex.get_card(tcgdex_id)
        except tcgdex.CardNotFound:
            raise CommandError(f"TCGdex has no card {tcgdex_id}.")
        except tcgdex.TCGdexError:
            if attempt == ATTEMPTS:
                raise CommandError(
                    f"Couldn't fetch {tcgdex_id}. Nothing was changed; run it again."
                )
            time.sleep(2 * attempt)


class Command(BaseCommand):
    help = "Load or refresh the sample collection that demo accounts copy."

    def handle(self, *args, **options):
        # Fetch everything first, so a failure partway leaves the old sample.
        entries = []
        for tcgdex_id, variant, condition, quantity in demo.SAMPLE_CARDS:
            card_data = fetch(tcgdex_id)
            if variant not in tcgdex.available_variants(card_data):
                raise CommandError(f"TCGdex no longer lists {variant} for {tcgdex_id}.")
            entries.append((card_data, variant, condition, quantity))

        owner = demo.load_sample(entries)

        items = queries.collection_items(owner)
        unpriced = items.filter(price__isnull=True).count()
        self.stdout.write(
            self.style.SUCCESS(
                f"Sample collection loaded: {len(items)} entries, "
                f"{unpriced} with no price."
            )
        )
        self.save_graded_prices(owner)

    def save_graded_prices(self, owner):
        """Look up the cards with sample checks, for demo accounts to see.

        It runs after the sample is loaded, so a failure here loses nothing.
        Prices less than a week old are left alone, to save credits.
        """
        standards = queries.centering_standards()
        for item in queries.sample_checked_items(owner):
            try:
                graded.look_up_if_stale(item, standards)
            except pricetracker.NotSetUp:
                self.warn("Graded prices aren't set up: PRICE_TRACKER_API_KEY is empty.")
                return
            except pricetracker.OutOfCredits:
                self.warn("Out of graded price credits. Run this again tomorrow.")
                return
            except (pricetracker.PriceTrackerError, tcgdex.TCGdexError):
                self.warn(
                    f"Couldn't get graded prices for {item.card.name}. Run this again."
                )
                continue
            date = queries.graded_lookup_date(item.card, item.variant)
            if date:
                self.stdout.write(f"Graded prices for {item.card.name} as of {date}.")
            else:
                self.warn(f"TCGdex gives no TCGplayer ID for {item.card.name}.")

    def warn(self, message):
        self.stdout.write(self.style.WARNING(message))
