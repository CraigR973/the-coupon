"""The football week that results are read by (Batch 274), without a database.

Monday to Sunday, named by its Saturday, and belonging to the season its Saturday falls in.
That is a different week from the league's Wednesday-to-Tuesday scoring week, which lives in
``services/football_week.py`` and must not be mistaken for this one.
"""

from __future__ import annotations

from datetime import date, timedelta

import pytest

from src.services.football_data import results_week, results_week_season, season_week_span
from src.services.football_week import football_week


@pytest.mark.parametrize(
    "day",
    [date(2026, 12, 14) + timedelta(days=offset) for offset in range(7)],
    ids=["mon", "tue", "wed", "thu", "fri", "sat", "sun"],
)
def test_every_day_from_monday_to_sunday_is_one_week_named_by_its_saturday(day: date) -> None:
    week = results_week(day)

    assert week.saturday == date(2026, 12, 19)
    assert (week.starts_on, week.ends_on) == (date(2026, 12, 14), date(2026, 12, 20))
    assert week.matches == 0


def test_the_next_monday_starts_the_next_week() -> None:
    assert results_week(date(2026, 12, 21)).saturday == date(2026, 12, 26)
    assert results_week(date(2026, 12, 13)).saturday == date(2026, 12, 12)


def test_monday_and_tuesday_are_not_filed_under_the_saturday_before() -> None:
    """The scoring week puts Tuesday 15 Dec under Saturday 12 Dec; results put it on the 19th."""
    tuesday = date(2026, 12, 15)

    assert football_week(tuesday) == (date(2026, 12, 9), date(2026, 12, 15))
    assert results_week(tuesday).saturday == date(2026, 12, 19)


def test_the_week_across_the_new_year_is_one_week() -> None:
    week = results_week(date(2026, 12, 31))

    assert (week.starts_on, week.saturday, week.ends_on) == (
        date(2026, 12, 28),
        date(2027, 1, 2),
        date(2027, 1, 3),
    )
    assert results_week_season(week.saturday) == 2026


@pytest.mark.parametrize(
    ("saturday", "season"),
    [
        (date(2026, 6, 27), 2025),
        (date(2026, 7, 4), 2026),
        (date(2027, 1, 2), 2026),
        (date(2027, 6, 26), 2026),
        (date(2027, 7, 3), 2027),
    ],
)
def test_a_week_belongs_to_the_season_its_saturday_falls_in(saturday: date, season: int) -> None:
    assert results_week_season(saturday) == season


def test_the_week_of_30_june_2026_is_wholly_2026_27() -> None:
    """Monday 29 and Tuesday 30 June are in 2025/26 by date, but their Saturday is 4 July."""
    week = results_week(date(2026, 6, 30))

    assert week.saturday == date(2026, 7, 4)
    assert results_week_season(week.saturday) == 2026


@pytest.mark.parametrize(
    ("season", "first_monday", "last_sunday"),
    [
        (2026, date(2026, 6, 29), date(2027, 6, 27)),
        (2027, date(2027, 6, 28), date(2028, 6, 25)),
        # 1 July 2028 and 30 June 2029 are both Saturdays: each is its season's own.
        (2028, date(2028, 6, 26), date(2029, 7, 1)),
    ],
)
def test_a_seasons_weeks_span_from_its_first_saturday_to_its_last(
    season: int, first_monday: date, last_sunday: date
) -> None:
    assert season_week_span(season) == (first_monday, last_sunday)


@pytest.mark.parametrize("season", range(2024, 2040))
def test_one_seasons_weeks_end_the_day_before_the_next_seasons_begin(season: int) -> None:
    _, last_sunday = season_week_span(season)
    next_monday, _ = season_week_span(season + 1)

    assert next_monday - last_sunday == timedelta(days=1)
    assert last_sunday.weekday() == 6
    assert next_monday.weekday() == 0
    assert results_week_season(results_week(last_sunday).saturday) == season
    assert results_week_season(results_week(next_monday).saturday) == season + 1
