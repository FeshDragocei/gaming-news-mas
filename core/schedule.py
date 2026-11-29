"""Расписание публикаций: окна, интервалы и следующий слот."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from pydantic import BaseModel, Field

from core.state import StateData


class ScheduleConfig(BaseModel):
    allowed_hours: list[int] = Field(
        default_factory=lambda: list(range(9, 22))
    )
    min_interval_minutes: int = 15
    max_posts_per_day: int = 10
    post_interval_minutes: int = 75


class ScheduleDecision(BaseModel):
    allowed: bool
    reason: str = ""


def _align_allowed(dt: datetime, config: ScheduleConfig) -> datetime:
    """Ближайшее время >= dt, попадающее в разрешённые часы."""
    if not config.allowed_hours:
        raise ValueError("allowed_hours is empty")

    candidate = dt.replace(second=0, microsecond=0)
    if dt.second or dt.microsecond:
        candidate += timedelta(minutes=1)

    for _ in range(24 * 7):
        if candidate.hour in config.allowed_hours:
            return candidate
        candidate = candidate.replace(minute=0) + timedelta(hours=1)

    return candidate


def next_slot(
    now: datetime,
    state: StateData,
    config: ScheduleConfig,
    scheduled: list[datetime] | None = None,
) -> datetime:
    """Следующий свободный слот с учётом публикаций и уже запланированных."""
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)

    candidate = _align_allowed(now, config)

    moments: list[datetime] = []
    for entry in state.published:
        try:
            moment = datetime.fromisoformat(entry.published_at)
        except ValueError:
            continue
        if moment.tzinfo is None:
            moment = moment.replace(tzinfo=timezone.utc)
        moments.append(moment.astimezone(now.tzinfo))

    for moment in scheduled or []:
        if moment.tzinfo is None:
            moment = moment.replace(tzinfo=now.tzinfo)
        moments.append(moment.astimezone(now.tzinfo))

    if moments:
        candidate = max(
            candidate,
            max(moments) + timedelta(
                minutes=config.post_interval_minutes
            ),
        )

    candidate = _align_allowed(candidate, config)

    same_day = [
        moment
        for moment in moments
        if moment.date() == candidate.date()
    ]
    if len(same_day) >= config.max_posts_per_day:
        next_day = candidate.date() + timedelta(days=1)
        candidate = _align_allowed(
            datetime.combine(
                next_day,
                datetime.min.time(),
                tzinfo=now.tzinfo,
            ),
            config,
        )

    return candidate


def check_schedule(
    now: datetime,
    state: StateData,
    config: ScheduleConfig,
) -> ScheduleDecision:
    """Можно ли публиковать прямо сейчас."""
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)

    if now.hour not in config.allowed_hours:
        return ScheduleDecision(
            allowed=False,
            reason=f"hour {now.hour} is outside allowed hours",
        )

    today = now.date()
    todays: list[datetime] = []
    for entry in state.published:
        try:
            moment = datetime.fromisoformat(entry.published_at)
        except ValueError:
            continue
        if moment.tzinfo is None:
            moment = moment.replace(tzinfo=timezone.utc)
        moment = moment.astimezone(now.tzinfo)
        if moment.date() == today:
            todays.append(moment)

    if len(todays) >= config.max_posts_per_day:
        return ScheduleDecision(
            allowed=False,
            reason="max posts per day reached",
        )

    if todays:
        last = max(todays)
        elapsed = (now - last).total_seconds() / 60
        if elapsed < config.min_interval_minutes:
            return ScheduleDecision(
                allowed=False,
                reason=(
                    f"min interval: {elapsed:.1f} min "
                    f"< {config.min_interval_minutes}"
                ),
            )

    return ScheduleDecision(allowed=True)
