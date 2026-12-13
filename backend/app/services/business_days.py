"""Business-day arithmetic for the proposal SLA (AA-08): weekends and public holidays are skipped.

Times are handled in Pakistan time. A call held on a weekend or holiday starts the clock at the
start of the next business day.
"""

from collections.abc import Iterable
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.assist import Holiday
from app.services import settings_service

PKT = ZoneInfo("Asia/Karachi")


class Calendar:
    def __init__(self, weekend: Iterable[int], holidays: Iterable[date]) -> None:
        self.weekend = set(weekend)
        self.holidays = set(holidays)

    def is_business_day(self, day: date) -> bool:
        return day.weekday() not in self.weekend and day not in self.holidays

    def next_business_day(self, day: date) -> date:
        day += timedelta(days=1)
        while not self.is_business_day(day):
            day += timedelta(days=1)
        return day

    def clock_start(self, moment: datetime) -> datetime:
        """The moment itself on a business day, else 00:00 of the next business day."""
        local = moment.astimezone(PKT)
        if self.is_business_day(local.date()):
            return local
        return datetime.combine(self.next_business_day(local.date()), time.min, PKT)

    def add(self, moment: datetime, days: int) -> datetime:
        """`days` business days after `moment`, at the same clock time."""
        start = self.clock_start(moment)
        day = start.date()
        for _ in range(days):
            day = self.next_business_day(day)
        return datetime.combine(day, start.timetz())

    def elapsed(self, start: datetime, now: datetime) -> int:
        """Business days that have begun since `start` (0 on the day of the call itself)."""
        first = self.clock_start(start).date()
        today = now.astimezone(PKT).date()
        count = 0
        day = first
        while day < today:
            day += timedelta(days=1)
            if self.is_business_day(day):
                count += 1
        return count


def calendar(db: Session) -> Calendar:
    cfg = settings_service.get(db, "architect_assist")
    days = db.scalars(select(Holiday.date))
    return Calendar(cfg.get("weekend_days", [5, 6]), days)
