"""'the last year / month / week' means the past 12 months / month / week up to today (a rolling period), while a bare 'last year' still means the previous calendar year.
Kept apart from test_agent_registry_planner.py so the committed tests there are untouched."""
import datetime as dt
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import pytest
from app.services.agent import planner as P

TODAY = dt.date(2026, 12, 10)


@pytest.mark.parametrize("text, want", [
    ("in the last year", ("2025-12-10", "2026-12-10")), ("over the past year", ("2025-12-10", "2026-12-10")), ("in the previous year", ("2025-12-10", "2026-12-10")),
    ("over the past month", ("2026-11-10", "2026-12-10")), ("the last week", ("2026-12-03", "2026-12-10")),
    ("last year", ("2025-01-01", "2025-12-31")), ("in last year", ("2025-01-01", "2025-12-31")),
])
def test_rolling_versus_calendar_last_year(text, want):
    got, rest = P.parse_dates(f"forest loss {text} in Pune", TODAY)
    assert got == want and "last" not in rest and "past" not in rest and "previous" not in rest


def test_a_month_back_wraps_the_year_and_clamps_the_day():
    assert P.parse_dates("x over the past month y", dt.date(2027, 1, 31))[0] == ("2026-12-28", "2027-01-31")
    assert P.parse_dates("x over the past month y", dt.date(2026, 3, 31))[0] == ("2026-02-28", "2026-03-31")


def test_the_phrase_does_not_leak_into_the_place_and_the_plan_uses_it():
    p = P.plan("fires in Uttarakhand in the last year", TODAY)
    assert p.ok and [(s.tool, s.place, s.start, s.end, s.dates_from) for s in p.steps] == [("fire_detection", "Uttarakhand", "2025-12-10", "2026-12-10", "query")]
    q = P.plan("land surface temperature in Jaipur over the past year", TODAY)
    assert q.ok and q.steps[0].place == "Jaipur"
