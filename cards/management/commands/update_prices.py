"""Save today's raw price of every card someone owns. Railway runs it once a day.

It also brings the demo's sample checks and grades up to date, keeps the graded
prices of its sample checks and sample photo card less than a week old, and
never looks up graded prices for any other card.
"""

import logging
import signal
import time

from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from cards import demo, queries, tcgdex
from cards.collection import save_prices

from .load_sample_collection import save_sample_graded_prices

logger = logging.getLogger(__name__)

PAUSE_SECONDS = 0.5  # between cards, to go easy on TCGdex
# Railway skips the next run while one is still going, so a stuck run is ended.
TIME_LIMIT_SECONDS = 60 * 60


def _give_up(signum, frame):
    # SystemExit isn't an Exception, so no "except Exception" below swallows it.
    raise SystemExit("update_prices stopped: it ran past its time limit.")


class Command(BaseCommand):
    help = "Save today's raw price for every card in any collection."

    def handle(self, *args, **options):
        signal.signal(signal.SIGALRM, _give_up)
        signal.alarm(TIME_LIMIT_SECONDS)
        try:
            self.update()
        finally:
            signal.alarm(0)

    def update(self):
        fetched = {}

        def get_card(tcgdex_id):
            # Kept, so a sample card isn't fetched again for its graded prices.
            if tcgdex_id not in fetched:
                fetched[tcgdex_id] = tcgdex.get_card_with_retries(tcgdex_id)
            return fetched[tcgdex_id]

        today = timezone.localdate()
        counts = self.update_raw_prices(today, get_card)
        owner = demo.sample_owner()
        if owner:
            demo.sync_sample_checks(owner)
            save_sample_graded_prices(self, owner, get_card=get_card)

        self.stdout.write(
            f"Prices for {today}: {counts['updated']} updated, "
            f"{counts['unpriced']} had no price, {counts['failed']} failed, "
            f"{counts['skipped']} already done."
        )
        # Cards that were skipped weren't tried, so they don't count.
        if counts["failed"] and not counts["updated"] and not counts["unpriced"]:
            raise CommandError("Every card that was tried failed.")

    def update_raw_prices(self, today, get_card):
        """Fetch each owned card that lacks a price today. Returns the counts."""
        counts = {"updated": 0, "unpriced": 0, "failed": 0, "skipped": 0}
        priced = queries.priced_variants(today)
        asked = False
        for card, variants in queries.owned_variants().items():
            # A variant with no price is never "done", so it's asked for again.
            if all((card.pk, variant) in priced for variant in variants):
                counts["skipped"] += 1
                continue
            if asked:
                time.sleep(PAUSE_SECONDS)
            asked = True
            try:
                saved = save_prices(card, get_card(card.tcgdex_id), variants)
            except Exception as error:
                # One bad card mustn't stop the rest, whatever is wrong with it.
                if not isinstance(error, tcgdex.TCGdexError):
                    logger.exception("Updating %s failed", card.tcgdex_id)
                self.stdout.write(
                    self.style.WARNING(f"Failed: {card.name} ({card.tcgdex_id}).")
                )
                counts["failed"] += 1
                continue
            counts["updated" if saved else "unpriced"] += 1
        return counts
