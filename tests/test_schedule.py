"""Тесты расписания."""
from datetime import datetime, timedelta, timezone

from core.schedule import ScheduleConfig, check_schedule, next_slot
from core.state import PublishedEntry, StateData

NOW = datetime(2026, 11, 22, 12, 0, tzinfo=timezone.utc)


def test_allows_inside_allowed_hours():
    config = ScheduleConfig(
        allowed_hours=[12],
        min_interval_minutes=15,
        max_posts_per_day=10,
    )
    assert check_schedule(NOW, StateData(), config).allowed


def test_blocks_outside_allowed_hours():
    config = ScheduleConfig(
        allowed_hours=[9],
        min_interval_minutes=15,
        max_posts_per_day=10,
    )
    decision = check_schedule(NOW, StateData(), config)
    assert not decision.allowed
    assert "outside" in decision.reason


def test_blocks_min_interval():
    state = StateData()
    state.published.append(
        PublishedEntry(
            url="https://a.com/1",
            published_at=NOW.replace(minute=55).isoformat(),
        )
    )
    config = ScheduleConfig(
        allowed_hours=[12],
        min_interval_minutes=15,
        max_posts_per_day=10,
    )
    decision = check_schedule(NOW, state, config)
    assert not decision.allowed
    assert "min interval" in decision.reason


def test_blocks_max_posts_per_day():
    state = StateData()
    for index in range(2):
        state.published.append(
            PublishedEntry(
                url=f"https://a.com/{index}",
                published_at=NOW.isoformat(),
            )
        )
    config = ScheduleConfig(
        allowed_hours=[12],
        min_interval_minutes=0,
        max_posts_per_day=2,
    )
    decision = check_schedule(NOW, state, config)
    assert not decision.allowed
    assert "max posts" in decision.reason


def test_next_slot_moves_to_allowed_hour():
    config = ScheduleConfig(
        allowed_hours=list(range(9, 22)),
        post_interval_minutes=75,
    )
    early = datetime(2026, 11, 22, 5, 0, tzinfo=timezone.utc)
    slot = next_slot(early, StateData(), config)
    assert slot == datetime(2026, 11, 22, 9, 0, tzinfo=timezone.utc)


def test_next_slot_uses_interval_after_last_published():
    state = StateData()
    state.published.append(
        PublishedEntry(
            url="https://a.com/1",
            published_at=datetime(
                2026, 11, 22, 11, 30, tzinfo=timezone.utc
            ).isoformat(),
        )
    )
    config = ScheduleConfig(
        allowed_hours=list(range(9, 22)),
        post_interval_minutes=75,
    )
    slot = next_slot(NOW, state, config)
    assert slot == datetime(2026, 11, 22, 12, 45, tzinfo=timezone.utc)


def test_next_slot_accounts_for_already_scheduled():
    config = ScheduleConfig(
        allowed_hours=list(range(9, 22)),
        post_interval_minutes=75,
    )
    slot = next_slot(
        NOW,
        StateData(),
        config,
        scheduled=[datetime(2026, 11, 22, 12, 0, tzinfo=timezone.utc)],
    )
    assert slot == datetime(2026, 11, 22, 13, 15, tzinfo=timezone.utc)


def test_next_slot_wraps_to_next_day():
    config = ScheduleConfig(
        allowed_hours=list(range(9, 21)),
        post_interval_minutes=75,
    )
    late = datetime(2026, 11, 22, 20, 30, tzinfo=timezone.utc)
    state = StateData()
    state.published.append(
        PublishedEntry(
            url="https://a.com/1",
            published_at=late.isoformat(),
        )
    )
    slot = next_slot(late, state, config)
    assert slot == datetime(2026, 11, 23, 9, 0, tzinfo=timezone.utc)


def test_next_slot_moves_to_next_day_when_max_reached():
    state = StateData()
    for index in range(2):
        state.published.append(
            PublishedEntry(
                url=f"https://a.com/{index}",
                published_at=NOW.isoformat(),
            )
        )
    config = ScheduleConfig(
        allowed_hours=list(range(9, 22)),
        max_posts_per_day=2,
        post_interval_minutes=75,
    )
    slot = next_slot(NOW, state, config)
    assert slot == datetime(2026, 11, 23, 9, 0, tzinfo=timezone.utc)
