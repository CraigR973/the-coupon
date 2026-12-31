"""Past results from odds-api.io, read through the football-data port (Batch 273).

``fixtures/odds_api_past_results.json`` holds rows exactly as the live API returned them on
19 Dec 2026: two FA Cup ties that went past 90 minutes, one that did not, four League One
results, and the one row of 77 that came without a 90-minute score.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import httpx
import pytest

from src.config import FootballDataProviderName, settings
from src.services.football_health import FootballTrouble, football_health
from src.services.football_provider import (
    CompetitionKey,
    FootballDataAPIError,
    FootballDataRefused,
    MatchResult,
    MatchState,
)
from src.services.football_session import build_football_provider
from src.services.odds_api import DEFAULT_BASE_URL, OddsApiProvider
from src.services.odds_api_football import OddsApiFootballData
from src.services.odds_cache import CachingOddsProvider
from src.services.odds_provider import OddsProvider, OddsProviderAPIError
from src.services.provider_budget import ProviderBudgetRefused, _category

RECORDED: dict[str, list[dict[str, Any]]] = json.loads(
    (Path(__file__).parent / "fixtures" / "odds_api_past_results.json").read_text()
)
FA_CUP = CompetitionKey(slug="england-fa-cup", name="England - FA Cup")
LEAGUE_ONE = CompetitionKey(slug="england-league-one", name="England - League One")
CYMRU_NORTH = CompetitionKey(
    slug="wales-cymru-championship-north", name="Wales - Cymru Championship, North"
)
NOW = datetime(2026, 12, 19, 6, 30, tzinfo=UTC)

Answer = Callable[[httpx.Request], httpx.Response]


def _recorded(request: httpx.Request) -> httpx.Response:
    return httpx.Response(200, json=RECORDED[request.url.params["league"]])


def _odds(answer: Answer, asked: list[httpx.Request] | None = None) -> OddsApiProvider:
    async def dispatch(request: httpx.Request) -> httpx.Response:
        if asked is not None:
            asked.append(request)
        return answer(request)

    return OddsApiProvider(
        "test-key",
        client=httpx.AsyncClient(
            transport=httpx.MockTransport(dispatch), base_url=DEFAULT_BASE_URL
        ),
    )


def _source(odds: OddsProvider) -> OddsApiFootballData:
    async def acquire() -> OddsProvider:
        return odds

    return OddsApiFootballData(acquire, clock=lambda: NOW)


async def _read(competition: CompetitionKey, answer: Answer = _recorded) -> list[MatchResult]:
    return await _source(_odds(answer)).fetch_results(competition, 2026, since=date(2026, 11, 19))


# ── What a reply becomes ──────────────────────────────────────────────────────


async def test_a_result_keeps_its_score_its_clubs_and_the_sources_own_ids() -> None:
    first = (await _read(LEAGUE_ONE))[0]

    assert first.provider_match_id == "oa:72341418"
    assert (first.home.provider_team_id, first.home.name) == ("oa:54", "Peterborough United")
    assert (first.away.provider_team_id, first.away.name) == ("oa:63", "Cambridge United")
    assert (first.home_goals, first.away_goals) == (1, 2)
    assert first.kickoff_utc == datetime(2026, 11, 28, 12, 30, tzinfo=UTC)
    assert (first.season, first.state, first.status) == (2026, MatchState.FINISHED, "FT")


async def test_a_tie_past_90_minutes_is_stored_with_its_final_score() -> None:
    """Newport won 3-2 after 2-2 at 90 minutes; Port Vale drew 2-2 and lost on penalties,
    which are never goals."""
    by_home = {result.home.name: result for result in await _read(FA_CUP)}

    newport = by_home["Rochdale AFC"]
    assert (newport.home_goals, newport.away_goals, newport.status) == (2, 3, "AET")
    port_vale = by_home["Port Vale"]
    assert (port_vale.home_goals, port_vale.away_goals, port_vale.status) == (2, 2, "Pen")
    assert by_home["Wimborne Town"].status == "FT"


async def test_a_result_without_a_90_minute_score_is_still_a_result() -> None:
    (buckley,) = await _read(CYMRU_NORTH)

    assert (buckley.home.name, buckley.home_goals, buckley.away_goals) == ("Buckley Town", 2, 0)


@pytest.mark.parametrize(
    "change",
    [
        {"status": "live"},
        {"status": "cancelled"},
        {"replacedBy": 99},
        {"date": None},
        {"scores": None},
        {"scores": {}},
        {"home": ""},
    ],
)
async def test_a_row_that_is_not_a_finished_match_is_left_out(change: dict[str, Any]) -> None:
    """``scores: {}`` above all: read with the settlement model it would be a 0-0 draw."""
    good, spoilt = RECORDED["england-league-one"][:2]

    results = await _read(LEAGUE_ONE, lambda _: httpx.Response(200, json=[good, spoilt | change]))

    assert [result.provider_match_id for result in results] == ["oa:72341418"]


async def test_a_club_without_an_id_is_known_by_name_alone() -> None:
    row = RECORDED["england-league-one"][0] | {"homeId": None}

    (result,) = await _read(LEAGUE_ONE, lambda _: httpx.Response(200, json=[row]))

    assert (result.home.provider_team_id, result.home.name) == ("", "Peterborough United")


async def test_an_answer_that_is_not_a_list_is_an_error_not_an_empty_month() -> None:
    with pytest.raises(FootballDataAPIError):
        await _read(LEAGUE_ONE, lambda _: httpx.Response(200, json={"message": "hello"}))


async def test_it_has_no_tables_and_no_opinion_on_a_fixture() -> None:
    source = _source(_odds(_recorded))

    assert await source.fetch_table(LEAGUE_ONE, 2026) is None
    assert await source.fetch_fixture_states(LEAGUE_ONE, 2026) == []
    assert await source.fetch_live_scores(LEAGUE_ONE, 2026) == []


# ── What is asked ─────────────────────────────────────────────────────────────


async def test_the_daily_window_is_one_request_that_stops_at_now() -> None:
    asked: list[httpx.Request] = []

    await _source(_odds(_recorded, asked)).fetch_results(
        LEAGUE_ONE, 2026, since=date(2026, 11, 19), until=date(2026, 12, 20)
    )

    (request,) = asked
    assert request.url.path == "/v3/historical/events"
    assert dict(request.url.params) == {
        "sport": "football",
        "league": "england-league-one",
        "from": "2026-11-19T00:00:00Z",
        "to": "2026-12-19T06:30:00Z",
        "apiKey": "test-key",
    }


async def test_a_long_window_is_asked_31_days_at_a_time_and_counted_once() -> None:
    asked: list[httpx.Request] = []

    results = await _source(_odds(_recorded, asked)).fetch_results(
        LEAGUE_ONE, 2026, since=date(2026, 9, 18)
    )

    assert [(r.url.params["from"], r.url.params["to"]) for r in asked] == [
        ("2026-09-18T00:00:00Z", "2026-10-19T00:00:00Z"),
        ("2026-10-19T00:00:00Z", "2026-11-19T00:00:00Z"),
        ("2026-11-19T00:00:00Z", "2026-12-19T06:30:00Z"),
    ]
    assert len(results) == 4


async def test_each_request_is_charged_to_the_plan_under_its_own_category() -> None:
    seen: list[str] = []

    def answer(request: httpx.Request) -> httpx.Response:
        seen.append(_category.get())
        return _recorded(request)

    odds = CachingOddsProvider(_odds(answer), ttl_seconds=60)
    before = odds.budget().hour_used

    await _source(odds).fetch_results(LEAGUE_ONE, 2026, since=date(2026, 11, 19))

    assert seen == ["results"]
    assert odds.budget().hour_used == before + 1


async def test_a_provider_with_no_past_results_says_so() -> None:
    """The default on the odds port, which the fakes and the Exchange keep."""

    class Bare(OddsApiProvider):
        fetch_past_results = OddsProvider.fetch_past_results

    with pytest.raises(OddsProviderAPIError):
        await Bare("test-key").fetch_past_results("england-league-one", NOW, NOW)


# ── When it will not answer ───────────────────────────────────────────────────


@pytest.mark.parametrize("status", [401, 403])
async def test_a_refusal_stops_the_run_and_tells_the_admins_what_was_said(status: int) -> None:
    body = {"error": "Historical data is only available on our paid plans"}

    with pytest.raises(FootballDataRefused):
        await _read(LEAGUE_ONE, lambda _: httpx.Response(status, json=body))

    alert = football_health.take_alert()
    assert alert is not None
    assert (alert.trouble, alert.source) == (FootballTrouble.blocked, "odds-api.io")
    assert alert.detail == (
        f"odds-api.io answered {status}. Historical data is only available on our paid plans"
    )


async def test_a_rate_limit_stops_the_run_without_an_alert() -> None:
    with pytest.raises(FootballDataRefused):
        await _read(LEAGUE_ONE, lambda _: httpx.Response(429))

    assert football_health.consecutive_failures == 1
    assert football_health.take_alert() is None


async def test_one_unreadable_answer_is_one_competitions_failure() -> None:
    with pytest.raises(FootballDataAPIError):
        await _read(LEAGUE_ONE, lambda _: httpx.Response(404))

    assert football_health.consecutive_failures == 1


async def test_our_own_allowance_running_out_is_not_the_sources_fault() -> None:
    class Spent(OddsApiProvider):
        async def fetch_past_results(self, *_: object) -> list[Any]:
            raise ProviderBudgetRefused("category_day", NOW)

    with pytest.raises(FootballDataRefused, match="category_day"):
        await _source(Spent("test-key")).fetch_results(LEAGUE_ONE, 2026, since=date(2026, 11, 19))

    assert football_health.consecutive_failures == 0


async def test_a_good_read_ends_an_outage_another_source_opened() -> None:
    """Which is how the admins hear that the football data FotMob stopped is back."""
    await _read(LEAGUE_ONE)

    recovery = football_health.take_recovery()
    assert recovery is not None
    assert recovery.ends(FootballTrouble.blocked, source="FotMob", endpoint="/api/data/leagues")


def test_the_setting_builds_this_source(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "football_data_provider", FootballDataProviderName.oddsapi)

    provider = build_football_provider()

    assert isinstance(provider, OddsApiFootballData)
    assert provider.is_odds_source
