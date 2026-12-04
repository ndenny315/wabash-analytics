from datetime import datetime, timedelta, timezone

import pytest

from wabash_ingest.windows import extract_window

HOUR = timedelta(hours=1)
D2 = datetime(2026, 10, 2)
D3 = datetime(2026, 10, 3)


def test_first_run_is_a_full_extract():
    w = extract_window(None, D2, HOUR)
    assert w.lower is None and w.upper == D2


def test_next_day_starts_an_hour_before_the_previous_end():
    w = extract_window(D2, D3, HOUR)
    assert w.lower == datetime(2026, 10, 1, 23) and w.upper == D3


def test_a_missed_day_is_covered_by_the_next_run():
    # Last loaded window ended 10-02; the run for 10-04 (ends 10-05) covers 10-02 to 10-05.
    w = extract_window(D2, datetime(2026, 10, 5), HOUR)
    assert w.lower == datetime(2026, 10, 1, 23)


def test_rerun_gets_the_same_window():
    assert extract_window(D2, D3, HOUR) == extract_window(D2, D3, HOUR)


def test_upper_bound_is_the_run_day_not_now():
    # Nothing about "now" goes in: a future-stamped row can't move the watermark.
    assert extract_window(D2, D3, HOUR).upper == D3


def test_rejects_aware_datetimes():
    with pytest.raises(ValueError):
        extract_window(None, D3.replace(tzinfo=timezone.utc), HOUR)


def test_rejects_a_window_that_ends_before_it_starts():
    with pytest.raises(ValueError):
        extract_window(datetime(2026, 10, 9), D3, HOUR)
