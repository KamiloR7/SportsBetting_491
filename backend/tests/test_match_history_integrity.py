
"""SCRUM-222: Regression tests for historical match eligibility."""

from datetime import datetime, timezone

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session

from app.services.prediction_service import (
    InsufficientHistoryError,
    MatchHistoryRepository,
)


@pytest.fixture
def history_db():
    """Create an isolated database without touching demonstration data."""
    # Use consistent UTC timestamp strings because SQLite compares
    # these values as text rather than PostgreSQL TIMESTAMPTZ values.
    engine = create_engine("sqlite:///:memory:")

    try:
        with Session(engine) as db:
            statements = [
                """
                CREATE TABLE leagues (
                    id INTEGER PRIMARY KEY,
                    abbreviation TEXT
                )
                """,
                """
                CREATE TABLE teams (
                    id INTEGER PRIMARY KEY,
                    name TEXT
                )
                """,
                """
                CREATE TABLE matches (
                    id INTEGER PRIMARY KEY,
                    league_id INTEGER,
                    home_team_id INTEGER,
                    away_team_id INTEGER,
                    start_time TIMESTAMP,
                    status TEXT,
                    home_score INTEGER,
                    away_score INTEGER
                )
                """,
                """
                INSERT INTO leagues VALUES
                    (1, 'NFL'), (2, 'MLB')
                """,
                """
                INSERT INTO teams VALUES
                    (1, 'Home'),
                    (2, 'Away'),
                    (3, 'Opponent A'),
                    (4, 'Opponent B')
                """,
                """
                INSERT INTO matches VALUES
                    (1, 1, 1, 3, '2026-01-01 12:00:00+00:00',
                     'final', 21, 14),
                    (2, 1, 4, 1, '2026-01-02 12:00:00+00:00',
                     'final', 17, 10),
                    (3, 1, 2, 3, '2026-01-01 12:00:00+00:00',
                     'final', 14, 7),
                    (4, 1, 4, 2, '2026-01-02 12:00:00+00:00',
                     'final', 14, 14),
                    (100, 1, 1, 2, '2026-01-03 20:00:00+00:00',
                     'scheduled', NULL, NULL)
                """,
            ]

            for statement in statements:
                db.execute(text(statement))

            db.commit()
            yield db
    finally:
        engine.dispose()


def test_eligible_history_produces_all_six_model_inputs(history_db):
    context = MatchHistoryRepository(history_db).get_context(100)

    assert context.features == pytest.approx({
        "home_win_rate": 0.5,
        "away_win_rate": 0.5,
        "home_avg_score": 15.5,
        "away_avg_score": 14.0,
        "home_avg_allowed": 15.5,
        "away_avg_allowed": 10.5,
    })

    assert context.home_history_games == 2
    assert context.away_history_games == 2


@pytest.mark.parametrize(
    "league_id, home_id, away_id, start_time, status, home_score, away_score",
    [
        (2, 1, 2, "2026-01-02 15:00:00+00:00", "final", 99, 0),
        (1, 1, 2, "2026-01-02 15:00:00+00:00", "scheduled", 99, 0),
        (1, 1, 2, "2026-01-02 15:00:00+00:00", "final", None, 0),
        (1, 1, 2, "2026-01-02 15:00:00+00:00", "final", 99, None),
        (1, 3, 4, "2026-01-02 15:00:00+00:00", "final", 99, 0),
        (1, 1, 2, "2026-01-03 00:00:00+00:00", "final", 99, 0),
    ],
    ids=[
        "different-league",
        "non-final-match",
        "missing-home-score",
        "missing-away-score",
        "unrelated-teams",
        "exact-midnight-cutoff",
    ],
)
def test_ineligible_matches_do_not_change_features(
    history_db,
    league_id,
    home_id,
    away_id,
    start_time,
    status,
    home_score,
    away_score,
):
    repository = MatchHistoryRepository(history_db)
    before = repository.get_context(100)

    history_db.execute(
        text("""
            INSERT INTO matches VALUES (
                200, :league_id, :home_id, :away_id,
                :start_time, :status, :home_score, :away_score
            )
        """),
        {
            "league_id": league_id,
            "home_id": home_id,
            "away_id": away_id,
            "start_time": start_time,
            "status": status,
            "home_score": home_score,
            "away_score": away_score,
        },
    )

    after = repository.get_context(100)

    assert after.features == before.features
    assert after.home_history_games == before.home_history_games
    assert after.away_history_games == before.away_history_games
    assert after.feature_cutoff == before.feature_cutoff


def test_game_immediately_before_cutoff_is_included(history_db):
    history_db.execute(text("""
        INSERT INTO matches VALUES (
            200, 1, 1, 2, '2026-01-02 23:59:59+00:00',
            'final', 28, 7
        )
    """))

    context = MatchHistoryRepository(history_db).get_context(100)

    assert context.feature_cutoff == datetime(
        2026, 1, 3, tzinfo=timezone.utc
    )

    assert context.home_history_games == 3
    assert context.away_history_games == 3

    assert context.features == pytest.approx({
        "home_win_rate": 2 / 3,
        "away_win_rate": 1 / 3,
        "home_avg_score": 59 / 3,
        "away_avg_score": 35 / 3,
        "home_avg_allowed": 38 / 3,
        "away_avg_allowed": 49 / 3,
    })


@pytest.mark.parametrize("team_id", [1, 2], ids=["home-team", "away-team"])
def test_prediction_rejects_one_team_without_history(history_db, team_id):
    history_db.execute(
        text("""
            DELETE FROM matches
            WHERE id != 100
              AND (
                  home_team_id = :team_id
                  OR away_team_id = :team_id
              )
        """),
        {"team_id": team_id},
    )

    with pytest.raises(InsufficientHistoryError, match="prior-day history"):
        MatchHistoryRepository(history_db).get_context(100)
