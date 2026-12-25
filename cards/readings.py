"""The daily limits on reading photos, and the record kept of every try.

Each reading costs money, so a try is written down before Claude is called and
counted against the limits. The photo is never part of it.
"""

from django.utils import timezone

from .demo import is_demo
from .models import PhotoReading

# Tries a day, counted from midnight New York time.
PER_PERSON = 25
PER_DEMO = 3
ALL_DEMOS = 30  # part of the site's 100, so demos can't use up everyone's
WHOLE_SITE = 100


class LimitReached(Exception):
    """No more photos may be read today. str() of it is safe to show on a page."""


def start(user, model):
    """Record a try before Claude is called, or raise LimitReached."""
    # Saved first and counted second, so requests arriving together can't all
    # slip under a limit. At worst, two going for the last place both miss it.
    demo = is_demo(user)
    row = PhotoReading.objects.create(user=user, model=model, is_demo=demo)
    today = PhotoReading.objects.filter(created_at__gte=_midnight())
    if today.filter(user=user).count() > (PER_DEMO if demo else PER_PERSON):
        message = (
            f"The demo can read {PER_DEMO} photos a day. Sign up to read more, "
            "or search by name below."
            if demo
            else f"You've had your {PER_PERSON} photo readings for today. They "
            "start again at midnight New York time."
        )
    elif demo and today.filter(is_demo=True).count() > ALL_DEMOS:
        message = (
            "Demo accounts have read all the photos they can today. Sign up to "
            "read more, or search by name below."
        )
    elif today.count() > WHOLE_SITE:
        message = (
            "Slabworthy has read all the photos it can today. Search by name "
            "below, or try again after midnight New York time."
        )
    else:
        return row
    row.delete()
    raise LimitReached(message)


def finish(row, input_tokens, output_tokens):
    """Add the tokens a try used. Both are None if Claude never answered."""
    row.input_tokens, row.output_tokens = input_tokens, output_tokens
    row.save(update_fields=["input_tokens", "output_tokens"])


def _midnight():
    # settings.TIME_ZONE is New York, so this is midnight there.
    return timezone.localtime().replace(hour=0, minute=0, second=0, microsecond=0)
