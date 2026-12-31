"""Results and form from odds-api.io's own past results — Batch 273, ADR 0010.

The odds provider keeps the final score of every match it lists, on every plan, for any
competition it carries. That is every competition on the cards, because it is where the
cards come from. It publishes no league table, so this source answers for results alone.

It differs from the other football sources in three ways, all carried by
:attr:`~src.services.football_provider.FootballDataProvider.is_odds_source`:

* **Its ids are not the stored ones.** ``teams`` and ``matches`` are keyed by FotMob's, so
  what it returns is joined to them by :mod:`src.services.result_identity` before it is
  written. Its own ids carry :data:`ID_PREFIX` so the two can never be mistaken.
* **It cannot check its own fixtures.** :mod:`src.services.slate_verification` exists to
  doubt this very source, so it skips it.
* **It spends the allowance members' prices use.** Requests go out under the ``results``
  budget category, which has its own caps and a Saturday pause, and the first refusal ends
  the run (:class:`~src.services.football_provider.FootballDataRefused`).
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from datetime import UTC, date, datetime, time, timedelta

from src.services.football_health import football_health
from src.services.football_provider import (
    CompetitionKey,
    FootballDataAPIError,
    FootballDataProvider,
    FootballDataRefused,
    LeagueTable,
    MatchResult,
    TeamRef,
    season_for,
)
from src.services.odds_provider import (
    OddsProvider,
    OddsProviderError,
    OddsProviderRateLimited,
    OddsProviderRefused,
    PastResult,
)
from src.services.odds_session import odds_session
from src.services.provider_budget import ProviderBudgetRefused, provider_category

#: Marks an id as odds-api.io's, in columns that also hold FotMob's bare numbers.
ID_PREFIX = "oa:"

#: The most one request may span.
MAX_SPAN = timedelta(days=31)

#: How the football source's health alert names this source and what it was asked for.
SOURCE = "odds-api.io"
ENDPOINT = "past results"


class OddsApiFootballData(FootballDataProvider):
    """The football-data port, answered by the shared odds client."""

    is_odds_source = True

    def __init__(
        self,
        acquire: Callable[[], Awaitable[OddsProvider]] = odds_session.acquire,
        *,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._acquire = acquire
        self._clock = clock

    async def close(self) -> None:
        """Nothing to release: the client belongs to the odds session."""

    async def fetch_table(self, competition: CompetitionKey, season: int) -> LeagueTable | None:
        """This source publishes no tables."""
        return None

    async def fetch_results(
        self,
        competition: CompetitionKey,
        season: int,
        *,
        since: date | None = None,
        until: date | None = None,
    ) -> list[MatchResult]:
        """The competition's finished matches, one request per 31 days asked for.

        The window never runs past now: nothing after it has been played. Without ``since``
        it opens with the season.
        """
        start = datetime.combine(since or date(season, 7, 1), time.min, UTC)
        end = self._clock()
        if until is not None:
            end = min(end, datetime.combine(until + timedelta(days=1), time.min, UTC))
        past: dict[str, PastResult] = {}
        while start < end:
            stop = min(start + MAX_SPAN, end)
            for result in await self._read(competition.slug, start, stop):
                past[result.provider_event_id] = result
            start = stop
        return [_as_match(competition, result) for result in past.values()]

    async def _read(self, slug: str, first: datetime, last: datetime) -> list[PastResult]:
        """One request, with whatever went wrong said in this port's words."""
        try:
            odds = await self._acquire()
            with provider_category("results"):
                results = await odds.fetch_past_results(slug, first, last)
        except ProviderBudgetRefused as exc:
            # Our own allowance, not the source, so nobody is told the source is in trouble.
            raise FootballDataRefused(f"held back by our own allowance: {exc.reason}") from exc
        except OddsProviderRefused as exc:
            self._failed(exc.status_code, exc.provider_said or "It gave no reason.")
            raise FootballDataRefused(str(exc)) from exc
        except OddsProviderRateLimited as exc:
            self._failed(429, str(exc))
            raise FootballDataRefused(str(exc)) from exc
        except OddsProviderError as exc:
            self._failed(None, str(exc))
            raise FootballDataAPIError(str(exc)) from exc
        football_health.request_succeeded(source=SOURCE, endpoint=ENDPOINT)
        return results

    @staticmethod
    def _failed(status: int | None, reason: str) -> None:
        football_health.request_failed(
            status=status, reason=reason, source=SOURCE, endpoint=ENDPOINT
        )


def _as_match(competition: CompetitionKey, past: PastResult) -> MatchResult:
    return MatchResult(
        provider_match_id=f"{ID_PREFIX}{past.provider_event_id}",
        competition=competition,
        season=season_for(past.kickoff_utc.date()),
        kickoff_utc=past.kickoff_utc,
        home=_club(past.home_id, past.home),
        away=_club(past.away_id, past.away),
        home_goals=past.home_goals,
        away_goals=past.away_goals,
        finished=True,
        status=past.status,
    )


def _club(club_id: str, name: str) -> TeamRef:
    return TeamRef(provider_team_id=f"{ID_PREFIX}{club_id}" if club_id else "", name=name)
