from __future__ import annotations

from datetime import date, timedelta


def service_dates(start: date, end_exclusive: date, open_weekdays) -> list[date]:
    """Open service days from `start` up to, but not including, `end_exclusive`."""
    out, d = [], start
    while d < end_exclusive:
        if d.weekday() in open_weekdays:
            out.append(d)
        d += timedelta(days=1)
    return out
