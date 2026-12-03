"""Correct the professional-nurse qualification's official exam portal URL.

The former catalog URL, exam.koreanurse.or.kr, is obsolete. The Korean
Nursing Association's current examination information and 2026 schedule are
published at https://exam.koreanursing.or.kr/www/front/exam/schedule.do.
"""

from __future__ import annotations

import argparse
import sqlite3
from pathlib import Path


DB = Path(__file__).resolve().parent / "catalog.sqlite3"
OLD = "https://exam.koreanurse.or.kr"
NEW = "https://exam.koreanursing.or.kr/www/front/exam/schedule.do"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    with sqlite3.connect(DB, timeout=30) as connection:
        row = connection.execute(
            "SELECT name, website FROM qualification WHERE id=?",
            ("NP:전문간호사",),
        ).fetchone()
        if row is None or row[0] != "전문간호사" or row[1] not in (OLD, NEW):
            raise ValueError(f"Unexpected professional-nurse catalog record: {row}")
        if args.apply and row[1] == OLD:
            connection.execute(
                "UPDATE qualification SET website=? WHERE id=? AND website=?",
                (NEW, "NP:전문간호사", OLD),
            )
    print(f"official_url={NEW} applied={args.apply}")


if __name__ == "__main__":
    main()
