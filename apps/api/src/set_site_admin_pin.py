"""Set the site admin's PIN from the owner's Mac, when it has been forgotten. Batch 303.

A member who forgets their PIN is reset by the site admin. Nobody can do that for the site
admin, so this is the way back. Run it only as ``docs/runbooks/site-admin-pin.md`` says,
through ``scripts/recover-site-admin-pin.sh``, which supplies production's settings::

    python -m src.set_site_admin_pin
    python -m src.set_site_admin_pin --after-rollback

It asks for the new PIN twice, hidden, and takes nothing secret on the command line. It
applies the rule the app applies, then does what choosing a PIN after a reset does: writes
the hash, clears the lockout, signs every device out and records it in the audit log. It
refuses unless there is exactly one active site admin.

``--after-rollback`` is for one case: production has been rolled back to an API whose sign-in
takes four digits only. It sets a four-digit PIN instead, and because that PIN is stored
unmarked, the current API asks for a longer one the next time it serves the account.

It never prints a name, a PIN, a hash or an address. A failure prints its type and nothing
else, because a database error's text can carry the address.
"""

from __future__ import annotations

import argparse
import asyncio
import getpass
import sys
import warnings
from collections.abc import Callable
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src import database
from src.auth import hash_pin_for, pin_refusal
from src.models.profile import Profile, UserRole
from src.services.credentials import STAGE_SET, pin_reset_audit, revoke_all_refresh_tokens

Ask = Callable[[str], str]


class Refused(Exception):
    """Nothing was written, and this is why. Safe to print."""


def ask_for_pin(ask: Ask, rule: UserRole) -> str:
    """The new PIN, typed twice. Refuses it by ``rule`` before the database is touched."""
    pin = ask("New PIN: ").strip()
    refused = pin_refusal(rule, pin)
    if refused is not None:
        raise Refused(refused)
    if ask("Confirm new PIN: ").strip() != pin:
        raise Refused("Those two PINs are different.")
    return pin


async def set_site_admin_pin(db: AsyncSession, pin: str, rule: UserRole) -> int:
    """Give the one active site admin this PIN. Returns the sessions signed out.

    ``rule`` is the role whose length rule the PIN met: ``admin`` normally, and ``player``
    after a rollback, which stores it unmarked. Commits nothing; the caller owns that.
    """
    refused = pin_refusal(rule, pin)
    if refused is not None:
        raise Refused(refused)
    admins = (
        (
            await db.execute(
                select(Profile)
                .where(
                    Profile.role == UserRole.admin,
                    Profile.deleted_at.is_(None),
                    Profile.is_active.is_(True),
                )
                .with_for_update()
            )
        )
        .scalars()
        .all()
    )
    if len(admins) != 1:
        raise Refused(f"There are {len(admins)} active site admins; this needs exactly one.")
    admin = admins[0]
    admin.pin_hash = hash_pin_for(rule, pin)
    admin.failed_login_count = 0
    admin.locked_until = None
    admin.updated_at = datetime.now(UTC).replace(tzinfo=None)
    revoked = await revoke_all_refresh_tokens(db, admin.id)
    db.add(pin_reset_audit(admin, admin, STAGE_SET))
    return revoked


async def run(*, after_rollback: bool, ask: Ask) -> int:
    rule = UserRole.player if after_rollback else UserRole.admin
    pin = ask_for_pin(ask, rule)
    async with database.AsyncSessionLocal() as db:
        revoked = await set_site_admin_pin(db, pin, rule)
        await db.commit()
    return revoked


def _ask_hidden(prompt: str) -> str:
    # Without a terminal `getpass` falls back to reading the PIN in the clear, with a
    # warning. Refuse instead: this is typed by a person or not at all.
    with warnings.catch_warnings():
        warnings.simplefilter("error", getpass.GetPassWarning)
        return getpass.getpass(prompt)


def main(argv: list[str] | None = None, ask: Ask = _ask_hidden) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument(
        "--after-rollback",
        action="store_true",
        help="set a four-digit PIN, for an API rolled back to one that takes only four",
    )
    args = parser.parse_args(argv)
    try:
        revoked = asyncio.run(run(after_rollback=args.after_rollback, ask=ask))
    except Refused as refused:
        print(f"Nothing was changed. {refused}")
        return 2
    except Exception as exc:  # Deliberately broad: its text may carry the address.
        print(f"Failed ({type(exc).__name__}). Try the new PIN; if it is refused, run this again.")
        return 1
    print(f"Done. The PIN is set and {revoked} signed-in sessions were ended. Sign in with it.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
