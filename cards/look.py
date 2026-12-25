"""Choices about how pages look, each remembered in a cookie.

The server can't see a phone's light or dark setting, so until a visitor picks
a mode the stylesheet follows the phone by itself.
"""

from django.conf import settings

MODES = ("light", "dark")
MODE_COOKIE = "mode"
ONE_YEAR = 365 * 24 * 60 * 60  # seconds


def chosen_mode(request):
    """Context processor: the visitor's mode, or "" to follow the phone."""
    mode = request.COOKIES.get(MODE_COOKIE)
    return {"mode": mode if mode in MODES else ""}


def remember(response, name, value):
    """Keep one choice in the visitor's browser for a year."""
    response.set_cookie(
        name,
        value,
        max_age=ONE_YEAR,
        secure=settings.SESSION_COOKIE_SECURE,
        httponly=True,
        samesite="Lax",
    )
