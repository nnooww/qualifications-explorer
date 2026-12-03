"""Apply the official national-professional 'not operating' remarks to an existing catalog.

The import in build_catalog.py applies the same rule to a fresh catalog. Run this
script after updating raw/national_professional.csv when retaining an existing DB.
"""

from __future__ import annotations

import argparse
import json
import sqlite3
from contextlib import closing
from pathlib import Path

from build_catalog import ROOT, clean, csv_rows


def sync_status(database: Path) -> list[str]:
    manifest = json.loads((ROOT / "manifest.json").read_text(encoding="utf-8"))
    source = next(item for item in manifest["datasets"] if item["slug"] == "national_professional")
    not_operating = [
        clean(row["자격명"])
        for _, row in csv_rows(source)
        if clean(row["비고"]) == "미운영"
    ]
    if len(not_operating) != len(set(not_operating)):
        raise ValueError("Duplicate national-professional names marked 미운영")

    with closing(sqlite3.connect(database, timeout=30)) as connection:
        with connection:
            connection.execute("BEGIN IMMEDIATE")
            found = {
                name for (name,) in connection.execute(
                    "SELECT name FROM qualification WHERE family='national_professional' AND source_id=?",
                    (source["id"],),
                )
            }
            missing = set(not_operating) - found
            if missing:
                raise ValueError(f"Catalog is missing official qualifications: {sorted(missing)}")

            connection.execute(
                "UPDATE qualification SET status=NULL WHERE family='national_professional' "
                "AND source_id=? AND status='미운영'",
                (source["id"],),
            )
            connection.executemany(
                "UPDATE qualification SET status='미운영' WHERE family='national_professional' "
                "AND source_id=? AND name=?",
                [(source["id"], name) for name in not_operating],
            )
    return not_operating


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, default=ROOT / "catalog.sqlite3")
    arguments = parser.parse_args()
    names = sync_status(arguments.database)
    print(json.dumps({"status": "미운영", "count": len(names), "names": names}, ensure_ascii=True))
