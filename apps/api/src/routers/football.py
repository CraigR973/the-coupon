"""Football data — league tables and previous results, drawn from the whole fixture pool.

``GET /api/v1/football/tables``  — a table per competition we hold data for.
``GET /api/v1/football/results`` — the latest finished matches across them.
``GET /api/v1/football/results/week`` — one football week of results, and the season's
weeks that have any (Batch 274).
``GET /api/v1/football/teams/{team_id}/season`` — one club's whole season (Batch 110).

The other half of Batch 16 is inline rather than here: each fixture on the pick screen
carries its two clubs' positions and form (``GameweekSlateResponse.fixtures[].context``).

**Neither endpoint calls a provider.** Everything comes from ``teams`` / ``matches`` /
``standings``, which the scheduled ingestion job fills. API-Football's free plan allows a
hundred requests a *day*, so a read path that could reach upstream would be exhausted by
one member refreshing — the mistake the odds side had to build a whole cache to undo.

**Untied from a league in Batch 51.** Both routes used to hang off ``/leagues/{slug}`` and
narrow to the competitions that league plays, which was never what the screen is for: a
member opens it to look at football, not at the subset of football their own card happens
to cover. The data was never league-scoped in the first place — :func:`pooled_competitions`
walks the shared pool and the ingested tables carry no league anywhere in them — so this
costs nothing upstream. Only the read narrowed, and now it does not.

Authentication still applies, but membership does not: a league table is public
information, and with the competition selection out of the picture there is no league
configuration left to protect.
"""

import uuid
from datetime import date, timedelta
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Path, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from src.auth import CurrentUser
from src.config import settings
from src.database import get_db
from src.services.football_data import (
    CompetitionTable,
    ResultEntry,
    ResultsWeek,
    TeamSeason,
    league_tables,
    pooled_competitions,
    recent_results,
    results_by_week,
    results_week,
    results_week_season,
    season_or_default,
    team_season_matches,
)
from src.services.football_provider import current_season
from src.services.gameweek import uk_today
from src.services.season_calendar import season_label

router = APIRouter(prefix="/api/v1/football", tags=["football"])

Db = Annotated[AsyncSession, Depends(get_db)]


@router.get("/tables", response_model=list[CompetitionTable])
async def competition_tables(
    player: CurrentUser,
    db: Db,
    season: int | None = None,
) -> list[CompetitionTable]:
    """League tables for every competition in the pool, in position order.

    ``season`` names the season by its starting year (2026-27 is ``2026``); it defaults to
    the configured one, or the season today falls in. Competitions with nothing stored —
    a cup, a division the provider does not carry, a season not yet ingested — are
    omitted, so an empty list means "no football data yet" rather than an error.

    "Every competition" means every one some league's card has covered, which is what the
    pool holds; it is not every competition in Britain. For the season the calendar is in it
    is the ones covered within the sync's lookback (Batch 305), so a competition that has
    left every card stops being served as current.

    Each row carries the matches behind its form line (Batch 53), on the same
    ``football_form_matches`` setting the pick screen uses, and for one more query over
    the whole read — see :func:`~src.services.football_data.league_tables`.
    """
    wanted = season_or_default(season or settings.football_season)
    # Batch 305 (SX289-05): the season the calendar is in lists only what the sync keeps
    # fresh, the competitions with a fixture on a card within its lookback. Eight that dropped
    # off every card in October went on being served with their October tables. Any other
    # season, a past one asked for by name or one a deployment pins, is an archive and stays
    # whole.
    since = (
        uk_today() - timedelta(days=settings.football_results_lookback_days)
        if wanted == current_season()
        else None
    )
    competitions = await pooled_competitions(db, since=since)
    return await league_tables(
        db, competitions, wanted, form_matches=settings.football_form_matches
    )


@router.get("/results", response_model=list[ResultEntry])
async def previous_results(
    player: CurrentUser,
    db: Db,
    days: Annotated[int | None, Query(ge=1, le=14)] = None,
) -> list[ResultEntry]:
    """Every finished match on the most recent match days, newest first.

    **Days, not rows** (Batch 71). The old ``limit`` was a flat row cap across every
    pooled competition at once — 20 by default — and the screen groups results by day and
    then by competition, so a busy Saturday lost most of its divisions off the end of it.
    Production on 2026-08-23 held 145 finished matches on 2026-08-22 across 17
    competitions; the newest twenty covered six of them.

    ``days`` names how many days *that have results* to return, so a Wednesday still
    answers with the weekend. Omitting it means the configured window.
    """
    competitions = await pooled_competitions(db)
    return await recent_results(
        db,
        competitions,
        days=days or settings.football_results_days,
        max_rows=settings.football_results_max_rows,
    )


#: Seasons the weekly read will name. Wide enough for any real one, and narrow enough that
#: date arithmetic at either end of it can never overflow into a server error.
FIRST_SEASON = 1900
LAST_SEASON = 2999


@router.get("/results/week", response_model=ResultsWeek)
async def results_for_a_week(
    player: CurrentUser,
    db: Db,
    season: Annotated[int | None, Query(ge=FIRST_SEASON, le=LAST_SEASON)] = None,
    week: Annotated[
        date | None,
        Query(description="Any date in the wanted Monday-to-Sunday week; its Saturday names it."),
    ] = None,
) -> ResultsWeek:
    """One football week of finished matches, and the season's weeks that have any.

    **The week is Monday to Sunday in London, named by its Saturday** (Batch 274) — not
    the league's Wednesday-to-Tuesday scoring week. ``week`` may be any day in it; the
    answer names the week by its Saturday either way. ``season`` (by starting year) and
    ``week`` are both optional:

    * neither — the newest week with results anywhere in the pool, in its season (the
      configured season, when one is set, narrows this to that season);
    * ``season`` alone — that season's newest week with results;
    * ``week`` — that week, in the season its Saturday falls in. With ``season`` too, the
      two must agree, or the request is refused with a 422.

    A week with no results is answered, not refused: no rows, and the nearest weeks in
    the season that have some. ``weeks`` lists every week of the season with results,
    oldest first, so the screen can step through them.

    **Never reaches a provider**, like every route in this module, and it reads the whole
    shared pool, as ``/results`` does. ``/results`` itself is unchanged.
    """
    if week is not None:
        # Checked on the date itself first, so the week's arithmetic cannot run off the
        # end of the calendar (a week in December 9999 has no Sunday).
        if not FIRST_SEASON <= week.year <= LAST_SEASON:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="That week is outside the seasons we name.",
            )
        saturday = results_week(week).saturday
        if season is not None and results_week_season(saturday) != season:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=(
                    f"The week of Saturday {saturday.day} {saturday:%b %Y} "
                    f"is not in {season_label(season)}."
                ),
            )
    competitions = await pooled_competitions(db)
    return await results_by_week(
        db,
        competitions,
        # The configured season only narrows a read that names neither; a week that
        # was asked for always answers in its own season.
        season=season if season is not None or week is not None else settings.football_season,
        week=week,
        max_rows=settings.football_results_week_max_rows,
    )


@router.get("/teams/{team_id}/season", response_model=TeamSeason)
async def team_season(
    player: CurrentUser,
    db: Db,
    team_id: Annotated[uuid.UUID, Path(description="The stored club, by its own id.")],
    competition: Annotated[str, Query(min_length=1, max_length=120)],
    season: int | None = None,
) -> TeamSeason:
    """One club's complete season in one competition, oldest match first (Batch 110).

    Everything the store holds for that club in that competition and season: results,
    the fixtures still to come, and the ones postponed or called off. Scores are ``null``
    until there is a final one, and ``state`` says which of those a row is — a reader
    cannot tell a fixture from an abandoned match by its empty score alone.

    Addressed by the club's **own id** rather than its name. Names are the one thing that
    cannot be trusted here — two providers spell the same club differently and two clubs
    in different divisions spell alike — so a name-addressed route would be the one place
    in this codebase where a similarly named team could be served by mistake.

    ``competition`` is required and ``season`` defaults to the configured one. Neither is
    inferable from the club: a club plays a league and a cup in the same year, and the
    caller is looking at one table when it asks.

    **Never reaches a provider**, like every other route in this module — the whole
    season comes out of ``matches``, which the scheduled sweep fills.

    404 when there is no such club. A club with nothing stored for that competition and
    season answers 200 with an empty list, because that is a real and different state:
    a division ingested for the first time has exactly that shape.
    """
    wanted = season_or_default(season or settings.football_season)
    found = await team_season_matches(db, team_id, competition, wanted)
    if found is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Team not found")
    return found
