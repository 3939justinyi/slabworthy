import time

from django.core.management.base import BaseCommand, CommandError

from cards import demo, queries, tcgdex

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
