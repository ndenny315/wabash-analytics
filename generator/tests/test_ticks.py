"""Rules for daily ticks: the slices that carry one day's inserts and changes.

Run from the repo root:  python -m pytest generator/tests
"""

from datetime import date, timedelta
from pathlib import Path

import pytest

import build_tick_sql
import config as cfg
import generate as gen

START = cfg.BACKFILL_THROUGH            # backfill cutoff the ticks continue from
END = cfg.HISTORY_END                   # 61 daily ticks after it


def days(first: date, last: date):
    d = first
    while d <= last:
        yield d
        d += timedelta(days=1)


def keyed(tables: dict[str, list[dict]]) -> dict[str, dict]:
    return {t: {r[gen.COLUMNS[t][0]]: r for r in rows} for t, rows in tables.items()}


def apply(db: dict[str, dict], tick: dict[str, list[dict]]) -> None:
    """Python copy of apply_tick.sql: insert new keys, update a key if the tick's row is as new or newer."""
    for table, rows in tick.items():
        pk = gen.COLUMNS[table][0]
        for row in rows:
            old = db[table].get(row[pk])
            if old is None or row["modified_date"] >= old["modified_date"]:
                db[table][row[pk]] = row


@pytest.fixture(scope="module")
def g():
    return gen.Generator().build()


@pytest.fixture(scope="module")
def ticks(g):
    return {d: g.tick(d) for d in days(START + timedelta(days=1), END)}


def test_backfill_plus_ticks_equals_a_later_backfill(g, ticks):
    db = keyed(g.snapshot(START))
    for d in sorted(ticks):
        apply(db, ticks[d])
    assert db == keyed(g.snapshot(END))


def test_replaying_old_ticks_changes_nothing(g, ticks):
    db = keyed(g.snapshot(END))
    for d in sorted(ticks):
        apply(db, ticks[d])
    assert db == keyed(g.snapshot(END))


def test_same_seed_same_tick():
    a, b = gen.Generator(), gen.Generator()
    for d in (date(2026, 10, 12), date(2026, 11, 16), date(2027, 3, 1)):
        assert a.tick(d) == b.tick(d)


def test_a_longer_timeline_does_not_change_history(g):
    shorter = gen.Generator(sim_end=END)
    assert shorter.snapshot(END) == g.snapshot(END)


def test_tick_rows_all_belong_to_that_day(ticks):
    for d, tick in ticks.items():
        gen.validate(tick, d)
        for table, rows in tick.items():
            for r in rows:
                assert r["modified_date"][:10] == d.isoformat() or r["created_date"][:10] == d.isoformat(), (d, table, r)
                assert r["modified_date"][:10] == d.isoformat(), f"{table} row in tick {d} was not touched that day"


def test_tick_inserts_get_keys_after_everything_before(g, ticks):
    seen = {t: len(rows) for t, rows in g.snapshot(START).items()}
    for d in sorted(ticks):
        for table, rows in ticks[d].items():
            pk = gen.COLUMNS[table][0]
            new = sorted(int(r[pk]) for r in rows if r["created_date"][:10] == d.isoformat())
            assert new == list(range(seen[table] + 1, seen[table] + 1 + len(new))), (d, table)
            seen[table] += len(new)


def test_ticks_carry_every_kind_of_change(ticks):
    kinds = set()
    for d, tick in ticks.items():
        for table, rows in tick.items():
            for r in rows:
                if r["created_date"][:10] != d.isoformat():
                    kinds.add((table, "deleted" if r["is_deleted"] == 1 else "updated"))
                if table == "receipt" and r["created_date"][:10] == d.isoformat() and \
                        (date.fromisoformat(r["created_date"][:10]) - date.fromisoformat(r["received_date"])).days >= 10:
                    kinds.add(("receipt", "late_arriving"))
    expected = {("purchase_order", "updated"), ("purchase_order", "deleted"),
                ("purchase_order_line", "deleted"), ("receipt", "updated"),
                ("supplier", "updated"), ("supplier", "deleted"), ("receipt", "late_arriving")}
    assert expected <= kinds, f"missing: {expected - kinds}"


def test_ridgeline_status_changes_arrive_on_their_days(ticks):
    for code, day, status in cfg.SUPPLIER_STATUS_CHANGES:
        if START < day <= END:
            changed = [s for s in ticks[day]["supplier"] if s["supplier_code"] == code]
            assert changed and changed[0]["qualification_status"] == status


def test_days_outside_the_timeline_are_refused(g):
    with pytest.raises(ValueError):
        g.tick(cfg.SIM_END + timedelta(days=1))


def test_apply_tick_sql_is_up_to_date():
    assert build_tick_sql.SQL_PATH.read_text(encoding="utf-8") == build_tick_sql.build(), \
        "sql/load/apply_tick.sql is stale: run python generator/build_tick_sql.py"
