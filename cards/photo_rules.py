"""What a photo must be like for the centering check. Change the rules here."""

# Shown on the check page, in this order.
PHOTO_RULES = (
    "Take the card out of its sleeve if you can.",
    "Lay the card on plain white paper.",
    "Shoot from straight above.",
    "Zoom to 2x so the card fills about half the photo.",
    "Keep the card upright in the photo, with its top at the top.",
    "Use soft, even light.",
    "Avoid glare and shadows.",
)

# What the server accepts. The file must also be a JPEG.
MAX_PHOTO_MB = 20
MAX_MEGAPIXELS = 50  # an iPhone's largest photos are 48
MAX_SIDE_RATIO = 3  # longer side to shorter side
