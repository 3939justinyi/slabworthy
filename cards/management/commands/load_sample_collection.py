import logging

from django.core.management.base import BaseCommand, CommandError

from cards import demo, graded, pricetracker, queries, tcgdex

logger = logging.getLogger(__name__)


def fetch(tcgdex_id):
    """One card from TCGdex, or a CommandError that says why not."""
    try:
        return tcgdex.get_card_with_retries(tcgdex_id)
    except tcgdex.CardNotFound:
        raise CommandError(f"TCGdex has no card {tcgdex_id}.")
    except tcgdex.TCGdexError:
        raise CommandError(
            f"Couldn't fetch {tcgdex_id}. Nothing was changed; run it again."
        )


def save_sample_graded_prices(command, owner, get_card=None):
    """Look up graded prices for demo accounts to see: see graded_demo_items.

    Prices less than a week old are left alone, to save credits. update_prices
    uses this too, and passes get_card so a card isn't fetched twice.
    """

    def warn(message):
        command.stdout.write(command.style.WARNING(message))

    standards = queries.centering_standards()
    wanted = queries.graded_demo_items(
        owner, demo.PHOTO_CARD, demo.SAMPLE_GRADE_CARDS
    )
    for item in wanted:
        try:
            graded.look_up_if_stale(item, standards, get_card=get_card)
        except pricetracker.NotSetUp:
            warn("Graded prices aren't set up: PRICE_TRACKER_API_KEY is empty.")
            return
        except pricetracker.OutOfCredits:
            warn("Out of graded price credits. Run this again tomorrow.")
            return
        except Exception as error:
            # The clients have already logged their own errors.
            if not isinstance(
                error, (pricetracker.PriceTrackerError, tcgdex.TCGdexError)
            ):
                logger.exception("Graded prices for %s failed", item.card.tcgdex_id)
            warn(f"Couldn't get graded prices for {item.card.name}. Run this again.")
            continue
        date = queries.graded_lookup_date(item.card, item.variant)
        if date:
            command.stdout.write(f"Graded prices for {item.card.name} as of {date}.")
        else:
            warn(f"TCGdex gives no TCGplayer ID for {item.card.name}.")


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
        # After the sample is loaded, so a failure here loses nothing.
        save_sample_graded_prices(self, owner)
