"""The sample collection and the throwaway demo accounts copied from it.

Both kinds of account have a colon in the username. The sign-up form rejects
colons, so no real person can have one of these names.
"""

import secrets
import uuid
from datetime import timedelta
from decimal import Decimal
from pathlib import Path

from django.contrib.auth.hashers import make_password
from django.contrib.auth.models import User
from django.db import transaction
from django.utils import timezone

from .centering import Centering
from .collection import (
    save_answers,
    save_card,
    save_price,
    save_real_grade,
    save_sample_check,
)
from .models import (
    CLEAN,
    CenteringCheck,
    CollectionItem,
    DemoStart,
    FlawArea,
    RealGrade,
)

SAMPLE_USERNAME = "sample:collection"
DEMO_PREFIX = "demo:"
DEMO_LIFETIME = timedelta(days=1)
MAX_DEMO_ACCOUNTS = 100
DEMOS_PER_IP = 5
DEMO_LIMIT_WINDOW = timedelta(hours=1)

# The card a demo can try both photo features on without owning a card: a real
# front and back, saved in sample_photos/ with no metadata.
PHOTO_CARD = "30th-107"  # Zamazenta, 30th Celebration
SAMPLE_PHOTOS = Path(__file__).parent / "sample_photos"

# (TCGdex ID, variant, condition, quantity)
SAMPLE_CARDS = [
    ("base1-4", "holo", "LP", 1),  # Charizard, Base Set
    ("base1-2", "holo", "MP", 1),  # Blastoise
    ("base1-15", "firstEdition", "NM", 1),  # Venusaur: no price
    ("base1-58", "normal", "HP", 4),  # Pikachu
    ("base1-88", "normal", "DMG", 2),  # Professor Oak (Trainer)
    ("base2-1", "holo", "LP", 1),  # Clefable, Jungle
    ("base3-4", "holo", "NM", 1),  # Dragonite, Fossil
    ("neo1-9", "holo", "MP", 1),  # Lugia, Neo Genesis
    ("neo2-13", "firstEdition", "LP", 1),  # Umbreon, Neo Discovery
    ("ex3-97", "holo", "NM", 1),  # Rayquaza ex
    ("dp1-1", "reverse", "LP", 1),  # Dialga
    ("dp3-3", "holo", "HP", 1),  # Charizard, Secret Wonders
    ("hgss1-21", "normal", "NM", 2),  # Furret
    ("bw1-1", "reverse", "NM", 3),  # Snivy
    ("bw4-54", "holo", "LP", 1),  # Mewtwo-EX
    ("sm1-164", "normal", "NM", 2),  # Grass Energy: no price
    ("sm115-7", "normal", "NM", 3),  # Charmander, Hidden Fates
    ("swsh3-136", "reverse", "NM", 2),  # Furret, Darkness Ablaze
    ("swsh7-95", "holo", "NM", 1),  # Umbreon VMAX
    ("swsh12.5-160", "holo", "NM", 1),  # Pikachu, Crown Zenith
    ("sv01-181", "normal", "NM", 4),  # Nest Ball (Trainer)
    ("sv03.5-004", "normal", "NM", 3),  # Charmander, 151
    ("sv03.5-006", "holo", "NM", 1),  # Charizard ex
    ("sv06-167", "holo", "LP", 2),  # Legacy Energy
    ("sv08-238", "holo", "NM", 1),  # Pikachu ex, Surging Sparks
    (PHOTO_CARD, "normal", "NM", 1),  # Zamazenta: has sample photos
]


# Made-up border widths in millimetres (left, right, top, bottom), so that demo
# visitors can see the grading answers. They aren't measurements of any card.
# The comments give the best company's answer at the prices of 2026-12-24.
SAMPLE_CHECKS = {
    # (TCGdex ID, variant): (front, back). All three cards are Near Mint.
    ("ex3-97", "holo"): (  # Rayquaza ex: "Worth it"
        (3.12, 2.88, 3.18, 2.82),
        (3.36, 2.64, 3.24, 2.76),
    ),
    ("sv08-238", "holo"): (  # Pikachu ex: "Only if it gets a 10"
        (3.06, 2.94, 3.12, 2.88),
        (3.30, 2.70, 3.18, 2.82),
    ),
    ("swsh7-95", "holo"): (  # Umbreon VMAX: "Not worth it"
        (3.42, 2.58, 3.24, 2.76),
        (3.66, 2.34, 3.48, 2.52),
    ),
}


# Made-up grades for four more cards, so that demo visitors can see Graded cards:
# (front widths, back widths, company, the grade it "got"), newest first. The
# widths are chosen so the app's highest grade is the comment's first one, with
# corners, edges and surface all answered as clean.
SAMPLE_GRADES = {
    ("base3-4", "holo"): (  # Dragonite: TAG 10, got 10
        (3.06, 2.94, 3.09, 2.91), (3.36, 2.64, 3.24, 2.76), "TAG", "10",
    ),
    ("swsh12.5-160", "holo"): (  # Pikachu: Beckett 9, got 9
        (3.27, 2.73, 3.15, 2.85), (3.96, 2.04, 3.48, 2.52), "Beckett", "9",
    ),
    ("sv03.5-006", "holo"): (  # Charizard ex: PSA 10, got 9
        (3.24, 2.76, 3.12, 2.88), (3.30, 2.70, 3.18, 2.82), "PSA", "9",
    ),
    ("bw1-1", "reverse"): (  # Snivy: PSA 8, got 9
        (3.72, 2.28, 3.24, 2.76), (3.54, 2.46, 3.36, 2.64), "PSA", "9",
    ),
}
# Their graded prices are never looked up, so they can't answer whether they're
# worth grading.
SAMPLE_GRADE_CARDS = [tcgdex_id for tcgdex_id, _ in SAMPLE_GRADES]


def _sample_visit(tcgdex_id, variant):
    """The same ID on every load, so a sample check is updated, not repeated."""
    return uuid.uuid5(uuid.NAMESPACE_URL, f"slabworthy:sample/{tcgdex_id}/{variant}")


@transaction.atomic
def load_sample(entries):
    """Make the sample collection match entries and save today's prices.

    entries is a list of (TCGdex record, variant, condition, quantity). Running
    this again updates rows in place instead of adding new ones.
    """
    owner, _ = User.objects.get_or_create(
        username=SAMPLE_USERNAME,
        # Nobody can log in as it.
        defaults={"is_active": False, "password": make_password(None)},
    )
    kept = []
    for card_data, variant, condition, quantity in entries:
        card = save_card(card_data)
        item, _ = CollectionItem.objects.update_or_create(
            user=owner,
            card=card,
            variant=variant,
            condition=condition,
            defaults={"quantity": quantity},
        )
        save_price(card, card_data, variant)
        kept.append(item.pk)
    owner.collection_items.exclude(pk__in=kept).delete()
    sync_sample_checks(owner)
    return owner


def _sample_check(item, front, back):
    """The item's sample check, saved or brought up to date."""
    visit = _sample_visit(item.card.tcgdex_id, item.variant)
    return save_sample_check(item, visit, Centering(*front), Centering(*back))


@transaction.atomic
def sync_sample_checks(owner):
    """Give the sample cards their checks and grades, and remove any others.

    It uses only the database, so the daily job can run it. A grade that's
    already saved is left as it was.
    """
    items = {
        (item.card.tcgdex_id, item.variant): item
        for item in owner.collection_items.select_related("card")
    }
    kept = [
        _sample_check(items[key], front, back).pk
        for key, (front, back) in SAMPLE_CHECKS.items()
        if key in items
    ]
    # Oldest first, so the first one listed is saved last and shows as newest.
    for key, (front, back, company, grade) in reversed(SAMPLE_GRADES.items()):
        if key not in items:
            continue
        check = _sample_check(items[key], front, back)
        save_answers(check, {area: CLEAN for area in FlawArea.values})
        save_real_grade(check, company, Decimal(grade))
        kept.append(check.pk)
    CenteringCheck.objects.filter(item__user=owner).exclude(pk__in=kept).delete()


def sample_owner():
    """The account holding the sample collection, or None before it's loaded."""
    return User.objects.filter(username=SAMPLE_USERNAME).first()


def delete_expired_demo_accounts():
    """Delete demo accounts over a day old, and their collections with them."""
    User.objects.filter(
        username__startswith=DEMO_PREFIX,
        date_joined__lt=timezone.now() - DEMO_LIFETIME,
    ).delete()


def delete_oldest_demo_accounts(keep):
    """Delete all but the newest `keep` demo accounts."""
    surplus = User.objects.filter(username__startswith=DEMO_PREFIX).order_by(
        "-date_joined", "-pk"
    )[keep:]
    User.objects.filter(pk__in=[user.pk for user in surplus]).delete()


class TooManyDemos(Exception):
    """This address has had its share of demo accounts for now."""


@transaction.atomic
def create_demo_account(ip_address):
    """A new account holding a copy of the sample collection.

    Uses only the database, never TCGdex. Returns None if the sample collection
    hasn't been loaded, rather than handing out an empty demo. Raises
    TooManyDemos when the address is over its hourly limit.
    """
    # Locking one row makes simultaneous requests take turns, so neither limit
    # can be slipped past by sending many at once.
    owner = User.objects.select_for_update().filter(username=SAMPLE_USERNAME).first()
    sample = list(CollectionItem.objects.filter(user=owner)) if owner else []
    if not sample:
        return None

    DemoStart.objects.filter(
        created_at__lt=timezone.now() - DEMO_LIMIT_WINDOW
    ).delete()
    if DemoStart.objects.filter(ip_address=ip_address).count() >= DEMOS_PER_IP:
        raise TooManyDemos
    DemoStart.objects.create(ip_address=ip_address)

    delete_expired_demo_accounts()
    delete_oldest_demo_accounts(keep=MAX_DEMO_ACCOUNTS - 1)  # room for this one
    # With no password given, create_user makes an unusable one.
    user = User.objects.create_user(username=DEMO_PREFIX + secrets.token_hex(8))
    copies = CollectionItem.objects.bulk_create(
        CollectionItem(
            user=user,
            card_id=item.card_id,
            variant=item.variant,
            condition=item.condition,
            quantity=item.quantity,
        )
        for item in sample
    )
    _copy_checks(sample, copies)
    return user


def _copy_checks(sample, copies):
    """Give each copied card the sample checks of the one it was copied from,
    with their grades.
    """
    copy_of = {item.pk: copy for item, copy in zip(sample, copies)}
    checks = list(CenteringCheck.objects.filter(item__in=sample, is_sample=True))
    # Oldest first, so grades saved at the same moment keep their order.
    grades = list(
        RealGrade.objects.filter(centering_check__in=checks).order_by("saved_at", "pk")
    )
    old = {check.pk: check for check in checks}
    for check in checks:
        check.pk, check.item = None, copy_of[check.item_id]
    CenteringCheck.objects.bulk_create(checks)
    for grade in grades:
        grade.pk, grade.centering_check = None, old[grade.centering_check_id]
    RealGrade.objects.bulk_create(grades)


def is_demo(user):
    return user.get_username().startswith(DEMO_PREFIX)


def has_sample_photos(user, item):
    """Whether this check page offers our photos in place of an upload."""
    return is_demo(user) and item.card.tcgdex_id == PHOTO_CARD


def sample_photo(side):
    """The bytes of the "front" or "back" sample photo."""
    return (SAMPLE_PHOTOS / f"zamazenta_{side}.jpg").read_bytes()


def demo_flag(request):
    """Context processor: gives every template an is_demo variable."""
    user = getattr(request, "user", None)
    return {"is_demo": bool(user and is_demo(user))}
