"""All actionable targets and exact historical results, without provider acquisition."""

import uuid
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, Request

from src.config import settings
from src.database import AsyncSessionLocal
from src.models.profile import UserRole
from src.rate_limit import limiter, per_user_key
from src.routers.two_game_protocol import GameRoute, GameUser
from src.services.two_game_member_weeks import NOT_IN_LEAGUE
from src.services.two_game_read_models import HomeGames, LeagueGames, MemberWeeks, WeekResults
from src.services.two_game_reads import GameReadRefused, GameReads

router = APIRouter(prefix="/api/v1", tags=["games"], route_class=GameRoute)


def game_reads() -> GameReads:
    return GameReads(AsyncSessionLocal, two_games_enabled=settings.two_games_enabled)


def refuse(error: GameReadRefused) -> HTTPException:
    return HTTPException(
        status_code=error.status,
        detail=dict(
            code=error.code,
            message="Player is not in this league"
            if error.code == NOT_IN_LEAGUE
            else "No accessible game target"
            if error.status == 404
            else "Check the requested history page",
        ),
    )


@router.get("/me/games", response_model=HomeGames)
@limiter.limit("120/minute", key_func=per_user_key)
async def home_games(
    request: Request, user: GameUser, season: Annotated[int | None, Query(ge=1, le=9998)] = None
) -> HomeGames:
    try:
        return await game_reads().read(user.id, season=season, page_size=5)
    except GameReadRefused as error:
        raise refuse(error) from error


@router.get("/leagues/{league_id}/games", response_model=LeagueGames)
@limiter.limit("120/minute", key_func=per_user_key)
async def league_games(
    request: Request,
    league_id: uuid.UUID,
    user: GameUser,
    cursor: Annotated[str | None, Query(max_length=256)] = None,
    page_size: Annotated[int, Query(ge=1, le=50)] = 20,
    season: Annotated[int | None, Query(ge=1, le=9998)] = None,
) -> LeagueGames:
    try:
        response = await game_reads().read(
            user.id, league_id=league_id, cursor=cursor, page_size=page_size, season=season
        )
        return response.leagues[0]
    except GameReadRefused as error:
        raise refuse(error) from error


@router.get("/leagues/{league_id}/weeks/{week_id}/results", response_model=WeekResults)
@limiter.limit("120/minute", key_func=per_user_key)
async def week_results(
    request: Request, league_id: uuid.UUID, week_id: uuid.UUID, user: GameUser
) -> WeekResults:
    try:
        return await game_reads().results(user.id, league_id, week_id)
    except GameReadRefused as error:
        raise refuse(error) from error


@router.get("/leagues/{league_id}/players/{player_id}/weeks", response_model=MemberWeeks)
@limiter.limit("120/minute", key_func=per_user_key)
async def member_weeks(
    request: Request,
    league_id: uuid.UUID,
    player_id: uuid.UUID,
    user: GameUser,
    season: Annotated[int | None, Query(ge=1, le=9998)] = None,
) -> MemberWeeks:
    """One member's picks in both games, every week of a season, newest first (Batch 270).

    For members of the league and site admins. Another member's Fantasy picks stay hidden
    until that week's Fantasy lock, here as on the week's member list.
    """
    try:
        return await game_reads().member_weeks(
            user.id,
            league_id,
            player_id,
            viewer_is_admin=user.role == UserRole.admin,
            season=season,
        )
    except GameReadRefused as error:
        raise refuse(error) from error
