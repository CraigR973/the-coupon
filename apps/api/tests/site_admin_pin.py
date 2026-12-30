"""A PIN hash for a test's site admin, so that it may use admin routes (Batch 303).

A site admin whose stored PIN is not marked as meeting the longer rule is refused every admin
route. Most tests need an admin who is past that, and are about something else, so they take
their hash from here. What earns the mark, and what happens without it, is tested in
``test_site_admin_pin.py``.
"""

from __future__ import annotations

from src.auth import hash_pin, hash_pin_for
from src.models.profile import UserRole

#: Long enough to be marked, and not too common.
SITE_ADMIN_PIN = "83514926"


def pin_hash_for(role: UserRole, member_pin: str = "8351") -> str:
    """``member_pin`` hashed for a player; :data:`SITE_ADMIN_PIN`, marked, for a site admin."""
    if role is UserRole.admin:
        return hash_pin_for(UserRole.admin, SITE_ADMIN_PIN)
    return hash_pin(member_pin)
