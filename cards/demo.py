"""The sample collection and the throwaway demo accounts copied from it.

Both kinds of account have a colon in the username. The sign-up form rejects
colons, so no real person can have one of these names.
"""

import secrets
from datetime import timedelta

from django.contrib.auth.hashers import make_password
from django.contrib.auth.models import User
from django.db import transaction
from django.utils import timezone

from .collection import save_card, save_price
from .models import CollectionItem

SAMPLE_USERNAME = "sample:collection"
DEMO_PREFIX = "demo:"
DEMO_LIFETIME = timedelta(days=1)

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
]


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
    return owner


def delete_expired_demo_accounts():
    """Delete demo accounts over a day old, and their collections with them."""
    User.objects.filter(
        username__startswith=DEMO_PREFIX,
        date_joined__lt=timezone.now() - DEMO_LIFETIME,
    ).delete()


@transaction.atomic
def create_demo_account():
    """A new account holding a copy of the sample collection.

    Uses only the database, never TCGdex. Returns None if the sample collection
    hasn't been loaded, rather than handing out an empty demo.
    """
    delete_expired_demo_accounts()
    sample = CollectionItem.objects.filter(user__username=SAMPLE_USERNAME)
    if not sample:
        return None
    # With no password given, create_user makes an unusable one.
    user = User.objects.create_user(username=DEMO_PREFIX + secrets.token_hex(8))
    CollectionItem.objects.bulk_create(
        CollectionItem(
            user=user,
            card_id=item.card_id,
            variant=item.variant,
            condition=item.condition,
            quantity=item.quantity,
        )
        for item in sample
    )
    return user


def demo_flag(request):
    """Context processor: gives every template an is_demo variable."""
    user = getattr(request, "user", None)
    return {"is_demo": bool(user and user.get_username().startswith(DEMO_PREFIX))}
