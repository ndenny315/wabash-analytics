"""Play one day of source-system activity before extracting it.

This stands in for the ERP's own nightly work: new POs, receipts, inspections,
status changes and soft deletes keyed in during the day. It is NOT part of the
pipeline. It exists so that replaying past days (catchup or a backfill) shows
each day's changes as they happened, instead of only the latest version of
every row.

Steps for day D:
1. Run the generator: `generate.py tick --date D` writes that day's CSVs.
2. Copy them into the shared folder that SQL Server sees as /tmp/wabash_tick.
3. Run sql/load/apply_tick.sql, the same script scripts/load_tick.ps1 uses.
   It MERGEs the day in one transaction and is safe to re-run.

It connects as sa because apply_tick.sql uses BULK INSERT from a file, and on
SQL Server for Linux only sysadmin may do that. The extract uses a separate
read-only login.
"""

from __future__ import annotations

import re
import shutil
import subprocess
import sys
import tempfile
from datetime import date
from pathlib import Path

GO_LINE = re.compile(r"^\s*GO\s*$", re.IGNORECASE | re.MULTILINE)


def run_generator_tick(generator_dir: str, seed: int, day: date, out_root: Path) -> Path:
    cmd = [sys.executable, str(Path(generator_dir) / "generate.py"), "--seed", str(seed),
           "--out", str(out_root), "tick", "--date", day.isoformat()]
    done = subprocess.run(cmd, capture_output=True, text=True)
    if done.returncode != 0:
        raise RuntimeError(f"generator failed ({done.returncode}):\n{done.stdout}\n{done.stderr}")
    print(done.stdout.strip())
    return out_root / "ticks" / day.isoformat()


def stage_tick_files(tick_dir: Path, exchange_dir: Path) -> list[str]:
    """Replace the CSVs in the shared folder with this day's."""
    files = sorted(tick_dir.glob("*.csv"))
    if not files:
        raise RuntimeError(f"no tick CSVs in {tick_dir}")
    exchange_dir.mkdir(parents=True, exist_ok=True)
    for old in exchange_dir.glob("*.csv"):
        old.unlink()
    for f in files:
        shutil.copyfile(f, exchange_dir / f.name)
        (exchange_dir / f.name).chmod(0o644)  # SQL Server runs as another user
    return [f.name for f in files]


def split_batches(script: str) -> list[str]:
    """Split a sqlcmd script on GO lines, as sqlcmd does."""
    return [b.strip() for b in GO_LINE.split(script) if b.strip()]


def apply_tick(conn, sql_path: str) -> list[tuple]:
    """Run apply_tick.sql batch by batch on one connection (its temp tables
    and transaction live in that session). Returns the summary rows."""
    script = Path(sql_path).read_text(encoding="utf-8")
    summary: list[tuple] = []
    cur = conn.cursor()
    for batch in split_batches(script):
        cur.execute(batch)
        while True:
            if cur.description:
                summary = cur.fetchall()
            if not cur.nextset():
                break
    return summary


def simulate_day(conn, day: date, *, generator_dir: str, seed: int, sql_path: str, exchange_dir: str) -> list[tuple]:
    with tempfile.TemporaryDirectory(prefix="wabash_tick_") as tmp:
        tick_dir = run_generator_tick(generator_dir, seed, day, Path(tmp))
        staged = stage_tick_files(tick_dir, Path(exchange_dir))
        print(f"Staged {len(staged)} CSVs for {day}")
        return apply_tick(conn, sql_path)
