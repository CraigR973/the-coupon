"""Run ``src.set_site_admin_pin`` against production through its session pooler.

Called by ``recover-site-admin-pin.sh`` inside ``railway run``, which puts production's
settings in this process and nowhere else. The database's own address answers over IPv6 only,
which this Mac may not have, so ``DATABASE_URL`` is pointed at the session pooler
(``docs/launch/L4_PRODUCTION_INFRASTRUCTURE.md``, "Connection modes") in memory, before
anything reads it. It is never printed, and nor is an error's text, which could carry it.

Setting a PIN needs the database and nothing else, so every other production value is dropped
before the app's code is imported. That also means a value Railway will not hand out (a sealed
one comes back empty) cannot stop this from starting.
"""

from __future__ import annotations

import os
import secrets
import sys
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

POOLER = "aws-1-eu-west-2.pooler.supabase.com:5432"
PROJECT_REF = "pugujiiojitstkilphrz"
API = Path(__file__).resolve().parent.parent / "apps" / "api"


def through_pooler(url: str) -> str:
    """``url`` pointed at the session pooler, whose user carries the project ref."""
    parts = urlsplit(url)
    credentials, at, _host = parts.netloc.rpartition("@")
    user, colon, password = credentials.partition(":")
    if not at or not user:
        raise ValueError("unexpected DATABASE_URL shape")
    if not user.endswith(f".{PROJECT_REF}"):
        user = f"{user}.{PROJECT_REF}"
    return urlunsplit(parts._replace(netloc=f"{user}{colon}{password}@{POOLER}"))


def keep_only_the_database() -> None:
    """Leave this process the pooler's address, and throwaway values the settings insist on."""
    kept = {
        name: os.environ[name]
        for name in ("HOME", "PATH", "TERM")
        if name in os.environ
    }
    database_url = through_pooler(os.environ["DATABASE_URL"])
    os.environ.clear()
    os.environ.update(
        kept,
        DATABASE_URL=database_url,
        ENVIRONMENT="development",
        JWT_ACCESS_SECRET=secrets.token_urlsafe(48),
        JWT_REFRESH_SECRET=secrets.token_urlsafe(48),
    )


def main(argv: list[str]) -> int:
    try:
        keep_only_the_database()
        sys.path.insert(0, str(API))
        from src.set_site_admin_pin import main as set_pin
    except Exception as exc:
        print(f"Could not start ({type(exc).__name__}). Nothing was changed.")
        return 1
    return set_pin(argv)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
