"""Which rows does a run extract?

A run for day D extracts the rows whose modified_date falls in a window:

    lower = (end of the last window loaded for an EARLIER day) - overlap
    upper = end of day D (the run's data_interval_end)

    modified_date >= lower AND modified_date < upper

Why these rules:
- upper is the end of the run's own day, not "now". Re-running day D later gives
  the same upper bound, and a row stamped in the future (a generator bug or a
  clock problem) can't push the watermark ahead and make later runs skip rows.
- lower looks at earlier days only, so re-running day D (or backfilling it after
  later days already ran) gets the same window as its first run.
- If a day was never loaded, the next run's lower bound falls back to the last
  day that was, so the gap is covered automatically.
- If a table was never loaded at all, lower is None: a full extract.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta


@dataclass(frozen=True)
class Window:
    lower: datetime | None  # None = no lower bound (first, full load)
    upper: datetime

    def describe(self) -> str:
        lo = "beginning" if self.lower is None else self.lower.isoformat(sep=" ")
        return f"modified_date >= {lo} and < {self.upper.isoformat(sep=' ')}"


def extract_window(previous_window_end: datetime | None, run_end: datetime, overlap: timedelta) -> Window:
    """Build the window for one table and one run.

    previous_window_end: latest window end recorded for this table by a run for
        an earlier day (from the watermark table), or None if there is none.
    run_end: the run's data_interval_end, as a naive UTC datetime.
    """
    if run_end.tzinfo is not None:
        raise ValueError("run_end must be naive UTC, like the source's modified_date")
    if previous_window_end is None:
        return Window(lower=None, upper=run_end)
    lower = previous_window_end - overlap
    if lower >= run_end:
        # Only possible if the watermark table holds a window end after this
        # run's day for an earlier day, which the DAG never writes.
        raise ValueError(f"lower bound {lower} is not before upper bound {run_end}")
    return Window(lower=lower, upper=run_end)
