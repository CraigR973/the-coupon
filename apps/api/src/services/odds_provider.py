"""The odds port — what The Coupon needs from any odds source, in its own vocabulary.

The game needs four things from a provider, and nothing else:

* ``fetch_slate(saturday)``  — that Saturday's British 15:00 kick-offs → :class:`Slate`.
* ``fetch_odds(event_ids)``  — the Match Odds + BTTS selections the provider actually
  prices → :class:`FixtureOdds`.
* ``settle(event_ids)``      — the finished result per event → :class:`EventSettlement`.
* ``fetch_competitions()``   — the competitions it carries → :class:`Competition`, which
  is what a league admin's competition picker offers.

plus a ``login`` / ``keep_alive`` / ``close`` lifecycle, which a session-based provider
uses and a key-based one no-ops.

Everything here is expressed in *the game's* terms — market, outcome, price — never a
provider's. That is the point of the port: a pick is identified by ``(fixture, market,
outcome)``, which is exactly the uniqueness rule the leaderboard already enforces, so no
provider identifier needs to survive into settlement. Betfair market/selection ids used
to leak all the way into the ``picks`` table; revision ``005`` removed them.

Implementations:

* :class:`~src.services.odds_api.OddsApiProvider` — odds-api.io priced by a single
  bookmaker (Bet365). The production source.
* :class:`~src.services.betfair.Betfair` — the Betfair Exchange, retained as a fallback.
* :class:`~src.services.betfair.FakeBetfair` — canned data for tests and staging.

See ``docs/adr/0002-replace-betfair-exchange-with-odds-api-io.md``.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Callable, Collection, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from enum import StrEnum
from zoneinfo import ZoneInfo

import structlog
from pydantic import BaseModel

log: structlog.stdlib.BoundLogger = structlog.get_logger(__name__)

# ── Slate rule ─────────────────────────────────────────────────────────────────

UK_TZ = ZoneInfo("Europe/London")
SATURDAY = 5  # date.weekday(): Monday=0 … Saturday=5
KICKOFF_HOUR = 15  # 15:00 UK local — "one Saturday's 3pm kick-offs"

MARKET_MATCH_ODDS = "MATCH_ODDS"
MARKET_BTTS = "BOTH_TEAMS_TO_SCORE"

#: How many events one upstream odds request may carry.
#:
#: The port's number rather than one provider's, because it is what turns a list of event
#: ids into a count of *requests* — the unit the plan is denominated in. Anything that
#: budgets, counts or reserves provider requests needs it, and importing the concrete
#: provider to get it would put the odds-api.io module in the cache's and the budget
#: suite's import graph. odds-api.io's ``/odds/multi`` rejects an eleventh id outright
#: (``_MULTI_ODDS_CHUNK``); a provider that batches differently overrides the arithmetic
#: by passing its own value to :class:`~src.services.odds_cache.CachingOddsProvider`.
EVENTS_PER_ODDS_REQUEST = 10


# ── Exceptions ─────────────────────────────────────────────────────────────────


class OddsProviderError(Exception):
    """Base error for any odds-provider failure.

    ``provider_said`` is the provider's own explanation, when it gave one (Batch 217). On
    31 Oct odds-api.io answered every Bet365 request with a ``403`` whose body said Bet365
    had moved to its paid plans, and the log said "rejected the API key": the one sentence
    that named the cause was dropped at the transport. It is kept apart from the message so
    a log line and the site admins' notice can each carry it as a field of its own.
    """

    def __init__(self, *args: object, provider_said: str = "") -> None:
        super().__init__(*args)
        self.provider_said = provider_said


class OddsProviderAuthError(OddsProviderError):
    """Authentication failed, or an operation was attempted before authenticating."""


class OddsProviderRefused(OddsProviderAuthError):
    """The provider answered ``401``/``403``: it will not serve this key what was asked.

    Batch 217. Separated from its parent because it wants a hold-off and a lapsed Betfair
    session does not. A re-login fixes the session at once; a refused key or plan stays
    refused until somebody changes the key, the bookmaker or the plan. So
    :class:`~src.services.odds_cache.CachingOddsProvider` asks once per hold-off rather than
    once per chunk on every card load, which on 31 Oct spent about 169 requests between
    06:27 and 10:36 UTC on the answer *no*.
    """

    #: Which of the two it was, for a notice that quotes the answer (Batch 273).
    status_code: int = 403


class OddsProviderKeyRejected(OddsProviderRefused):
    """A ``401``/``403`` whose words name no bookmaker: the key itself is refused."""


class OddsProviderBookmakerNotOnPlan(OddsProviderRefused):
    """A ``403`` whose words name the pinned bookmaker: the key's plan does not cover it.

    The 31 Oct body was ``{"error":"Bet365 is only available on our paid plans. Upgrade at
    https://odds-api.io/dashboard"}``. The key still works for everything else, so the fix
    is another bookmaker or a paid plan, never a new key, which is why the two are told
    apart.
    """

    def __init__(self, *args: object, provider_said: str = "", bookmaker: str = "") -> None:
        super().__init__(*args, provider_said=provider_said)
        self.bookmaker = bookmaker


class OddsProviderAPIError(OddsProviderError):
    """The provider returned an error, or a response we cannot use."""


class OddsProviderBadRequest(OddsProviderAPIError):
    """The provider rejected the request itself (``400``) — the ids, not the plan.

    Batch 119, from a second live defect. ``/odds/multi`` answers
    ``400 One or more eventIds not found`` when **any** id in the chunk is unknown, and
    odds-api.io expires an id once its match has been played. Production held 738
    already-played fixtures in the pool, so one dead id in a chunk of ten was taking the
    whole sweep down: ``fixtures=202 priced=0`` three times in one evening, with the
    degraded banner, on a settled round.

    Separated from its parent so the two can be told apart where it matters. A ``500`` or
    a network blip says nothing about any particular fixture and is worth asking again;
    a ``400`` on a chunk means at least one of those ids is gone, and a ``400`` on a
    *single* id is a durable fact about that one fixture —
    :class:`~src.services.odds_cache.CachingOddsProvider` records it through Batch 114's
    marker rather than re-asking forever.
    """


class OddsProviderRateLimited(OddsProviderAPIError):
    """The provider refused because the plan's quota is already spent (``429``).

    Separated from its parent in Batch 114 because the two want opposite handling. A
    network blip or a ``500`` is worth retrying on the next page load — the provider may
    well be back. A ``429`` says the budget is gone, and every retry against it is another
    request charged for the answer *no*: on 2026-09-05 one member tapping twice inside a
    second bought two of them against an empty allowance.

    :class:`~src.services.odds_cache.CachingOddsProvider` holds a short cooldown on this
    type alone, so a rate limit costs one request rather than one per attempt.
    """


class OddsFailure(StrEnum):
    """Why a price could not be had, as one of five answers an admin can act on. Batch 217.

    What the pick refusal's log line, the refill's log line and the site admins' notice
    name. The words are the port's, not a provider's, so a notice reads the same whichever
    source is live.
    """

    BOOKMAKER_NOT_ON_PLAN = "bookmaker_not_on_plan"
    KEY_REJECTED = "key_rejected"
    #: A ``429``, or the hold-off one started.
    RATE_LIMITED = "rate_limited"
    #: A ``400`` on the fixture's own id: the provider no longer knows it.
    FIXTURE_REFUSED = "fixture_refused"
    #: Anything else: a ``5xx``, the network, a body that could not be read.
    PROVIDER_ERROR = "provider_error"


def odds_failure(exc: OddsProviderError) -> OddsFailure:
    """The reason ``exc`` stands for. The types nest, so the most specific is asked first."""
    if isinstance(exc, OddsProviderBookmakerNotOnPlan):
        return OddsFailure.BOOKMAKER_NOT_ON_PLAN
    if isinstance(exc, OddsProviderAuthError):
        return OddsFailure.KEY_REJECTED
    if isinstance(exc, OddsProviderRateLimited):
        return OddsFailure.RATE_LIMITED
    if isinstance(exc, OddsProviderBadRequest):
        return OddsFailure.FIXTURE_REFUSED
    return OddsFailure.PROVIDER_ERROR


# ── Domain models ──────────────────────────────────────────────────────────────


class Market(StrEnum):
    MATCH_ODDS = MARKET_MATCH_ODDS
    BOTH_TEAMS_TO_SCORE = MARKET_BTTS


class Outcome(StrEnum):
    HOME = "HOME"
    DRAW = "DRAW"
    AWAY = "AWAY"
    YES = "YES"
    NO = "NO"


class Selection(BaseModel):
    """One offerable pick — a market + outcome the provider currently prices.

    ``price`` is a :class:`~decimal.Decimal` rather than a float because it is frozen
    onto ``picks.odds_at_pick`` (``Numeric(6, 2)``) and then multiplied to award points.
    odds-api.io returns prices as strings; parsing them through ``float`` first would
    reintroduce binary rounding into a value the player is scored on.
    """

    market: Market
    outcome: Outcome
    runner_name: str
    price: Decimal


class FixtureOdds(BaseModel):
    """The priced selections for a single fixture (across Match Odds + BTTS)."""

    provider_event_id: str
    home: str
    away: str
    selections: list[Selection]


@dataclass(frozen=True)
class OddsSnapshot:
    """Prices for a set of events, and whether the source was actually reachable.

    ``degraded`` is true when these are whatever could be salvaged from a *failed*
    refresh — last known prices, or none at all — rather than a live answer. It is the
    browsing path's return type alone: freezing a price onto a pick calls
    :meth:`OddsProvider.fetch_odds`, which raises rather than degrading.

    ``observed`` is the events this call actually put a question to the provider about and
    got a definite answer for — the ones whose presence or absence from ``odds`` is
    *evidence* rather than an artefact of the cache. Batch 114 needs the distinction to
    write ``fixtures.odds_unpriced_since_utc``: an event served from cache, withheld to
    protect the pick reserve, or lost to a failed refresh says nothing about what the
    bookmaker prices, and marking it on that basis would take a pickable fixture off the
    card. Empty on every path that did not reach upstream, which is the safe default.
    """

    odds: list[FixtureOdds]
    degraded: bool
    observed: frozenset[str] = frozenset()


class Competition(BaseModel):
    """One competition a provider carries — a catalogue entry, not a fixture.

    The field names match :class:`SlateFixture`'s pair deliberately: what an admin ticks
    in the picker is the same identifier a fixture is later tagged with, so a stored
    selection can be compared against a slate without a translation step.
    """

    competition_id: str
    competition: str


class SlateFixture(BaseModel):
    """One British match inside a league's slate window."""

    provider_event_id: str
    home: str
    away: str
    kickoff_utc: datetime
    competition: str
    competition_id: str
    #: The provider's own word for the state of the fixture, verbatim (Batch 49).
    #:
    #: Carried so a postponement can be acted on while the round is still open, rather
    #: than only at settlement hours after it was played. Only :func:`is_void_status`
    #: reads it, and only an *explicit* void word means anything: the empty default is
    #: "this source does not say", which is the honest answer for a Betfair catalogue
    #: (it lists open markets and nothing else) and for a slate rebuilt out of the
    #: fixture pool, where no status was ever stored.
    status: str = ""


class Slate(BaseModel):
    """A round's worth of fixtures — everything inside one league's window."""

    starts_on: date
    fixtures: list[SlateFixture]


class CensusPage(BaseModel):
    """A bounded global page; completeness is independent of eligible fixture count."""

    fixtures: list[SlateFixture]
    raw_count: int
    next_cursor: str | None
    complete: bool


class PastResult(BaseModel):
    """One finished match out of the provider's own history (Batch 273).

    Any match in a competition, not only one a card has held, so it carries the clubs' ids
    as well as their names: a club keeps one id across its league and its cups. An id is
    empty when the provider has none for that club.

    The goals are the final score, extra time included and a shoot-out never, which is what
    a results list prints. It is not what settles a pick: :meth:`OddsProvider.settle` is.
    """

    provider_event_id: str
    kickoff_utc: datetime
    home: str
    away: str
    home_id: str = ""
    away_id: str = ""
    home_goals: int
    away_goals: int
    #: How it finished: ``FT``, ``AET`` after extra time, ``Pen`` after a shoot-out.
    status: str = "FT"


class OutcomeResult(BaseModel):
    """Whether one market+outcome won, once its market has a final result."""

    market: Market
    outcome: Outcome
    won: bool


class EventSettlement(BaseModel):
    """The final result of one fixture, in market/outcome terms.

    ``settled_markets`` is what separates *not yet* from *nothing to award*: a pick whose
    market is absent stays pending, while a pick whose market settled but whose outcome
    never appears is void (a removed runner, or a market the provider stopped offering).
    ``void`` covers the whole-fixture case — postponed or abandoned — where every pick on
    the event scores nothing rather than losing.
    """

    provider_event_id: str
    status: str
    settled: bool
    void: bool = False
    settled_markets: list[Market] = []
    outcomes: list[OutcomeResult] = []
    #: Batch 294. When the provider says the match kicked off, if it says. A result read
    #: after the Monday 00:00 void counts only for a match played before that deadline,
    #: and this is how a match moved to a later day is told apart from one played on time.
    kickoff_utc: datetime | None = None
    #: Batch 295. Why a finished match is *not* settled, when a person has to settle it.
    #: Set with ``settled=False``, so every pick on it stays pending exactly as it does
    #: for a match still being played; the reason is what tells the admins. The one
    #: reason today is :data:`HELD_EXTRA_TIME`.
    held: str | None = None


#: Batch 295. The match went to extra time and the provider gave no score after 90 minutes.
#: Both markets are priced on the 90 minutes and the headline goals include extra time, so
#: settling on the headline could pay the wrong side (the Newport pick of 5 Dec). The legs
#: wait for an admin to enter the score after 90 minutes in Admin → Results.
HELD_EXTRA_TIME = "extra_time_without_90"


# ── Shared helpers ─────────────────────────────────────────────────────────────


def as_utc(value: datetime) -> datetime:
    """Return a timezone-aware UTC datetime (assume UTC for naive inputs)."""
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def iso_z(value: datetime) -> str:
    """Serialise to the ``…Z`` UTC form both providers' time filters expect."""
    return as_utc(value).strftime("%Y-%m-%dT%H:%M:%SZ")


# Every word a provider uses for "this fixture produced no result". Shared by settlement,
# which marks a called-off fixture's picks ``void`` rather than lost, and by discovery,
# which takes a fixture off an open round before anybody is stuck on it (Batch 49). One
# list, because the two must never disagree about what a postponement is.
#
# Matching is exact per entry after case-folding, never a prefix test, so an unknown word
# is *not* void: a vocabulary change leaves a fixture on the card and its picks pending
# for the settle retries rather than silently stripping a live round.
VOID_STATUSES: frozenset[str] = frozenset(
    {
        "cancelled",
        "canceled",
        "postponed",
        "abandoned",
        "suspended",
        "interrupted",
        "walkover",
        "awarded",
        "deleted",
    }
)


def is_void_status(status: str) -> bool:
    """Whether ``status`` is a provider's word for a fixture that produces no result."""
    return status.strip().casefold() in VOID_STATUSES


@dataclass(frozen=True)
class SlateWindow:
    """When a league's round runs — a range in UK local time, plus its lock.

    Batch 14 lifted this out of module constants so leagues can differ. The product
    shipped with a single Saturday 15:00 kick-off, which is this range with its start
    equal to its end; a league playing Friday 19:00 to Monday 22:00 is
    ``(FRIDAY, 19*60) → (MONDAY, 22*60)``. Weekdays follow ``date.weekday()``, minutes
    are from local midnight.

    Anchored in ``Europe/London`` throughout, so a window is correct under both BST
    and GMT — the season spans August (BST) to May (GMT).
    """

    start_weekday: int = SATURDAY
    start_minute: int = KICKOFF_HOUR * 60
    end_weekday: int = SATURDAY
    end_minute: int = KICKOFF_HOUR * 60
    lock_offset_minutes: int = 30

    @property
    def span_days(self) -> int:
        """Whole days from the window's start weekday to its end weekday."""
        return (self.end_weekday - self.start_weekday) % 7

    def first_start_on_or_after(self, today: date) -> date:
        """The next date this window opens on, today included."""
        return today + timedelta(days=(self.start_weekday - today.weekday()) % 7)

    def opens_at(self, starts_on: date) -> datetime:
        """Aware local instant the window opens for a round starting ``starts_on``."""
        return datetime(starts_on.year, starts_on.month, starts_on.day, tzinfo=UK_TZ) + timedelta(
            minutes=self.start_minute
        )

    def closes_at(self, starts_on: date) -> datetime:
        """Aware local instant the window closes — may be days after it opened."""
        end_day = starts_on + timedelta(days=self.span_days)
        return datetime(end_day.year, end_day.month, end_day.day, tzinfo=UK_TZ) + timedelta(
            minutes=self.end_minute
        )

    def utc_before_open(self, starts_on: date, minutes: int) -> datetime:
        """Naive-UTC instant ``minutes`` before this window opens on ``starts_on``.

        The anchor every per-league offset is measured from. Batch 27's pick-open
        instant is a second such offset and lives on the league rather than here, so a
        league that only differs by *when picks open* still hashes to the same window
        and shares one provider fetch (see ``discover_fixtures``).
        """
        local = self.opens_at(starts_on) - timedelta(minutes=minutes)
        return local.astimezone(UTC).replace(tzinfo=None)

    def locks_at(self, starts_on: date) -> datetime:
        """Naive-UTC instant picks lock: ``lock_offset_minutes`` before it opens."""
        return self.utc_before_open(starts_on, self.lock_offset_minutes)

    def query_bounds(self, starts_on: date) -> tuple[datetime, datetime]:
        """UTC [start, end) covering every local day the window touches.

        Deliberately wider than the window itself: providers filter by time range, so
        this asks for whole days and :meth:`contains` decides which of the returned
        kick-offs actually qualify. A window whose start equals its end would
        otherwise be an empty query.
        """
        start_local = datetime(starts_on.year, starts_on.month, starts_on.day, tzinfo=UK_TZ)
        end_local = start_local + timedelta(days=self.span_days + 1)
        return start_local.astimezone(UTC), end_local.astimezone(UTC)

    def contains(self, kickoff_utc: datetime, starts_on: date) -> bool:
        """True when a kick-off falls inside the window, endpoints included.

        Inclusive at both ends so the default point window — start equal to end —
        still matches the 15:00 kick-offs it describes.
        """
        local = as_utc(kickoff_utc).astimezone(UK_TZ)
        return self.opens_at(starts_on) <= local <= self.closes_at(starts_on)


#: The rule the product shipped with, and the default every league still gets.
SATURDAY_THREE_PM = SlateWindow()


def split_event_name(name: str) -> tuple[str, str] | None:
    """Split an event name ``"Home v Away"`` into ``(home, away)``.

    Both providers name football events home-first. Returns ``None`` when the name
    doesn't follow that shape so callers can degrade gracefully.
    """
    for separator in (" v ", " vs ", " @ "):
        if separator in name:
            home, _, away = name.partition(separator)
            home, away = home.strip(), away.strip()
            if home and away:
                return home, away
    return None


def match_odds_outcome(runner_name: str, home: str, away: str) -> Outcome:
    """Map a Match Odds runner to HOME / AWAY / DRAW.

    Match Odds has exactly three runners: the two team names and the draw. Anything that
    isn't the home or away team is the draw.
    """
    name = runner_name.strip().casefold()
    if name == home.strip().casefold():
        return Outcome.HOME
    if name == away.strip().casefold():
        return Outcome.AWAY
    return Outcome.DRAW


def btts_outcome(runner_name: str) -> Outcome | None:
    """Map a BTTS runner ("Yes" / "No") to YES / NO; ``None`` for anything unexpected."""
    name = runner_name.strip().casefold()
    if name == "yes":
        return Outcome.YES
    if name == "no":
        return Outcome.NO
    return None


def outcomes_from_score(home_goals: int, away_goals: int) -> list[OutcomeResult]:
    """Derive both markets' results from a final score.

    This is the substance of the odds-api.io migration. Betfair reported a winning runner
    directly from the Exchange market book; odds-api.io reports the score, so Match Odds
    comes from comparing the two numbers and Both Teams To Score from both being non-zero.
    Every outcome is reported — winners *and* losers — so a pick on a losing outcome is
    resolved as ``lost`` rather than mistaken for a missing market.
    """
    if home_goals > away_goals:
        winner = Outcome.HOME
    elif away_goals > home_goals:
        winner = Outcome.AWAY
    else:
        winner = Outcome.DRAW
    both_scored = home_goals > 0 and away_goals > 0
    return [
        OutcomeResult(market=Market.MATCH_ODDS, outcome=Outcome.HOME, won=winner is Outcome.HOME),
        OutcomeResult(market=Market.MATCH_ODDS, outcome=Outcome.DRAW, won=winner is Outcome.DRAW),
        OutcomeResult(market=Market.MATCH_ODDS, outcome=Outcome.AWAY, won=winner is Outcome.AWAY),
        OutcomeResult(market=Market.BOTH_TEAMS_TO_SCORE, outcome=Outcome.YES, won=both_scored),
        OutcomeResult(market=Market.BOTH_TEAMS_TO_SCORE, outcome=Outcome.NO, won=not both_scored),
    ]


# ── The port ───────────────────────────────────────────────────────────────────


class OddsProvider(ABC):
    """What The Coupon requires of an odds source.

    Four domain operations plus a session lifecycle. Providers authenticated by an API
    key implement ``login`` / ``keep_alive`` as no-ops; the shared session
    (:mod:`src.services.odds_session`) drives the lifecycle identically either way.
    """

    @abstractmethod
    async def login(self) -> str:
        """Establish a session and return its token (``""`` when none is needed)."""

    @abstractmethod
    async def keep_alive(self) -> None:
        """Refresh the current session so it doesn't time out."""

    @abstractmethod
    async def close(self) -> None:
        """Release any client resources held by the provider."""

    @abstractmethod
    async def fetch_slate(
        self,
        window: SlateWindow,
        starts_on: date,
        *,
        competition_ids: Collection[str] | None = None,
    ) -> Slate:
        """Return the British kick-offs inside ``window`` for the round on ``starts_on``.

        Takes the window rather than a bare date because since Batch 14 the slate rule
        is per-league: what counts as "this round's fixtures" is the league's setting,
        not a constant.

        ``competition_ids`` narrows the fetch itself to those competitions; ``None`` —
        the default, and what shared discovery always passes — is every UK competition
        the source carries. It is an argument rather than the caller filtering the
        result because the cost *is* the fan-out: one request per competition. Only a
        fetch nobody else shares may narrow it (see
        :func:`src.services.gameweek.refresh_slate`); narrowing a shared one would save
        one league's requests by denying another league its fixtures.
        """

    @abstractmethod
    async def fetch_competitions(self) -> list[Competition]:
        """Every competition this provider carries for the countries the game plays.

        The catalogue a league admin picks from. Deliberately *not* derived from stored
        fixtures: until Batch 21 it was, so a league whose slate had never run had
        nothing to tick and "all UK leagues" was the only usable setting.

        Abstract rather than a non-abstract default returning ``[]``, because an empty
        catalogue is indistinguishable from "this source carries nothing" and the picker
        would silently show the very emptiness this replaced. Every implementation
        answers for itself, and it is cheap on both: one already-memoised ``/leagues``
        call on odds-api.io, one ``listCompetitions`` on the Exchange.
        """

    async def fetch_census_page(
        self, week_label: date, *, cursor: str | None = None, limit: int = 5000
    ) -> CensusPage:
        """Optional pagination: a legacy slate cannot prove a complete census.

        Nonabstract so existing legacy providers and fakes keep their contract.
        """
        raise OddsProviderAPIError("This provider does not offer a paginated weekend census")

    async def fetch_event_page(
        self, first: datetime, last: datetime, *, cursor: str | None = None, limit: int = 5000
    ) -> CensusPage:
        """Optional global census for arbitrary legacy calendar windows too."""
        raise OddsProviderAPIError("This provider does not offer a paginated event census")

    async def fetch_past_results(
        self, competition_id: str, first: datetime, last: datetime
    ) -> list[PastResult]:
        """Optional: one competition's finished matches between two instants (Batch 273).

        Feeds results and form through
        :class:`~src.services.odds_api_football.OddsApiFootballData`; nothing in the game
        reads it. Nonabstract for the reason the censuses above are.
        """
        raise OddsProviderAPIError("This provider does not offer past results")

    @abstractmethod
    async def fetch_odds(
        self, event_ids: Sequence[str], *, max_age_seconds: float | None = None
    ) -> list[FixtureOdds]:
        """Snapshot the priced Match Odds + BTTS selections for the given events.

        ``max_age_seconds`` is the caller's freshness ceiling: "do not serve me a
        price older than this". Providers that always go upstream satisfy any
        ceiling and ignore it; only :class:`~src.services.odds_cache.CachingOddsProvider`
        acts on it, tightening its TTL for the call. It exists because browsing the
        slate and freezing a price at pick time want very different freshness for
        very different costs against the provider's rate limit.
        """

    async def fetch_odds_best_effort(
        self, event_ids: Sequence[str], *, max_age_seconds: float | None = None
    ) -> OddsSnapshot:
        """:meth:`fetch_odds` for the browsing path — degrades instead of raising.

        The pick screen is the one every member opens, and until Batch 48 its
        availability was wired straight to a third party's rate limit: a ``429`` from the
        provider propagated out of ``fetch_odds`` and the whole slate answered ``500``.
        Browsing tolerates far less than that. A slightly stale price beats a broken
        screen, and a card with *no* prices still shows the fixtures, which beats an
        error page. **Freezing a price onto a pick is the opposite case** and keeps
        calling :meth:`fetch_odds`, because a winner scores ``round(odds × 10)`` from
        that number and a price we could not confirm is a wrong score, not a degraded one.

        This default has nothing to fall back *to*, so it degrades to no prices at all.
        :class:`~src.services.odds_cache.CachingOddsProvider` overrides it with the
        entries it is already holding, and the provider handed to a request is always
        the cached one (``deps.get_odds_provider``), so that override is the live path.
        """
        try:
            odds = await self.fetch_odds(event_ids, max_age_seconds=max_age_seconds)
        except OddsProviderError as exc:
            log.warning("odds unavailable, serving none", events=len(event_ids), error=repr(exc))
            return OddsSnapshot(odds=[], degraded=True)
        # A provider with no cache went upstream for every id and came back, so every one
        # of them got a definite answer — which is exactly what `observed` means. The
        # cached override reports the subset it actually refilled instead.
        return OddsSnapshot(odds=odds, degraded=False, observed=frozenset(event_ids))

    async def fetch_odds_for_pick(
        self,
        event_ids: Sequence[str],
        *,
        max_age_seconds: float | None = None,
        before_upstream: Callable[[], None],
    ) -> list[FixtureOdds]:
        """Strict pick-time prices, charging immediately before real upstream work.

        Providers without a cache always go upstream for a non-empty request, so the
        default invokes the callback before :meth:`fetch_odds`. The production cache
        overrides this method and invokes it only for a miss, inside its refill lock.

        The callback is deliberately synchronous: the installation limiter is an
        in-process atomic hit, and nothing may yield between admission and the provider
        call or a cold burst could pass the budget before any request was counted.
        """
        if event_ids:
            before_upstream()
        return await self.fetch_odds(event_ids, max_age_seconds=max_age_seconds)

    @abstractmethod
    async def settle(self, event_ids: Sequence[str]) -> list[EventSettlement]:
        """Report the final result of each event, in market/outcome terms."""
