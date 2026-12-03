"""Import official NCS study references into the qualification catalog.

Run after collect_files.py and build_catalog.py:
    python build_study_sources.py

The NCS source qualification code (for example B021) is distinct from the
four-digit Q-Net exam code. Both are retained as text and never joined by code.
Only a unique exact name match to a national technical qualification creates
a catalog link; otherwise qualification_id stays NULL for later review.
"""

from __future__ import annotations

import csv
import hashlib
import json
import sqlite3
from collections import defaultdict
from pathlib import Path


ROOT = Path(__file__).resolve().parent
DB = ROOT / "catalog.sqlite3"
MANIFEST = ROOT / "manifest.json"
NCS_SLUG = "ncs_qualification_units"
STANDARD_SLUG = "technical_training_standard"


def clean(value: str | None) -> str | None:
    if value is None:
        return None
    value = value.strip()
    return value or None


def number(value: str | None, label: str, line: int) -> int | None:
    value = clean(value)
    if value is None:
        return None
    if not value.isdecimal():
        raise ValueError(f"Non-numeric {label} on CSV line {line}: {value!r}")
    return int(value)


def source_rows(source: dict):
    path = ROOT / source["raw_path"]
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    if digest != source["sha256"]:
        raise ValueError(f"Source file changed since collection: {path}")
    with path.open("r", encoding=source["encoding"], newline="") as handle:
        yield from enumerate(csv.DictReader(handle), start=2)


def unique_name_matches(connection: sqlite3.Connection) -> dict[str, str]:
    by_name: dict[str, list[str]] = defaultdict(list)
    for name, identifier in connection.execute(
        "SELECT name, id FROM qualification WHERE family = 'national_technical'"
    ):
        by_name[name].append(identifier)
    return {name: ids[0] for name, ids in by_name.items() if len(ids) == 1}


def create_schema(connection: sqlite3.Connection) -> None:
    connection.executescript(
        """
        CREATE TABLE IF NOT EXISTS training_standard (
            id TEXT PRIMARY KEY,
            source_id TEXT NOT NULL REFERENCES source_dataset(id),
            source_row INTEGER NOT NULL,
            source_record_id TEXT,
            source_qualification_code TEXT NOT NULL,
            qualification_name TEXT NOT NULL,
            qualification_id TEXT REFERENCES qualification(id),
            standard_version TEXT,
            training_goal TEXT,
            total_training_hours INTEGER,
            basic_ability_hours INTEGER,
            mandatory_ability_hours INTEGER,
            optional_ability_hours INTEGER,
            effective_on TEXT,
            raw_payload_json TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS ncs_qualification_unit (
            id TEXT PRIMARY KEY,
            source_id TEXT NOT NULL REFERENCES source_dataset(id),
            source_row INTEGER NOT NULL,
            source_qualification_code TEXT NOT NULL,
            qualification_name TEXT NOT NULL,
            qualification_id TEXT REFERENCES qualification(id),
            standard_version TEXT,
            administering_body TEXT,
            ability_unit_code TEXT NOT NULL,
            ability_unit_name TEXT,
            ability_unit_type_code TEXT,
            ability_unit_type_name TEXT,
            minimum_training_hours INTEGER,
            total_training_hours INTEGER,
            mandatory_ability_hours INTEGER,
            optional_ability_hours INTEGER,
            basic_ability_hours INTEGER,
            raw_payload_json TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS training_standard_code_version_idx
            ON training_standard(source_qualification_code, standard_version);
        CREATE INDEX IF NOT EXISTS training_standard_qualification_idx
            ON training_standard(qualification_id);
        CREATE INDEX IF NOT EXISTS ncs_unit_code_version_idx
            ON ncs_qualification_unit(source_qualification_code, standard_version);
        CREATE INDEX IF NOT EXISTS ncs_unit_qualification_idx
            ON ncs_qualification_unit(qualification_id);
        CREATE INDEX IF NOT EXISTS ncs_unit_ability_idx
            ON ncs_qualification_unit(ability_unit_code);
        """
    )


def upsert_source(connection: sqlite3.Connection, source: dict) -> None:
    connection.execute(
        """INSERT INTO source_dataset (
            id, title, provider, source_url, raw_path, retrieved_at_kst,
            source_modified_at, sha256, raw_row_count
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(id) DO UPDATE SET
            title=excluded.title, provider=excluded.provider,
            source_url=excluded.source_url, raw_path=excluded.raw_path,
            retrieved_at_kst=excluded.retrieved_at_kst,
            source_modified_at=excluded.source_modified_at,
            sha256=excluded.sha256, raw_row_count=excluded.raw_row_count""",
        (
            source["id"], source["title"], source["provider"],
            source["source_url"], source["raw_path"], source["retrieved_at_kst"],
            source.get("source_modified_at"), source["sha256"], source["rows"],
        ),
    )


def import_standard(connection: sqlite3.Connection, source: dict, matches: dict[str, str]) -> dict:
    upsert_source(connection, source)
    connection.execute("DELETE FROM training_standard WHERE source_id = ?", (source["id"],))
    linked = 0
    unlinked_names = set()
    count = 0
    for line, row in source_rows(source):
        code = clean(row["종목코드"])
        name = clean(row["종목명"])
        if not code or not name:
            raise ValueError(f"Missing training standard code/name on CSV line {line}")
        qualification_id = matches.get(name)
        linked += qualification_id is not None
        if qualification_id is None:
            unlinked_names.add(name)
        connection.execute(
            """INSERT INTO training_standard VALUES
            (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                f"{source['id']}:{line}", source["id"], line, clean(row["순번"]),
                code, name, qualification_id, clean(row["편성기준버전코드"]),
                clean(row["교육훈련목표"]),
                number(row["교육훈련기준시간총계"], "total training hours", line),
                number(row["직업기초능력기준시간"], "basic ability hours", line),
                number(row["필수능력단위기준시간"], "mandatory ability hours", line),
                number(row["선택능력단위기준시간"], "optional ability hours", line),
                clean(row["적용기준일자"]),
                json.dumps(row, ensure_ascii=False, sort_keys=True),
            ),
        )
        count += 1
    if count != source["rows"]:
        raise ValueError(f"Training standard row count changed: {count} != {source['rows']}")
    return {"rows": count, "linked_rows": linked, "unlinked_names": sorted(unlinked_names)}


def import_units(connection: sqlite3.Connection, source: dict, matches: dict[str, str]) -> dict:
    upsert_source(connection, source)
    connection.execute("DELETE FROM ncs_qualification_unit WHERE source_id = ?", (source["id"],))
    linked = 0
    unlinked_names = set()
    count = 0
    for line, row in source_rows(source):
        code = clean(row["자격종목코드"])
        name = clean(row["자격종목명"])
        unit_code = clean(row["능력단위코드"])
        if not code or not name or not unit_code:
            raise ValueError(f"Missing NCS code/name/unit on CSV line {line}")
        qualification_id = matches.get(name)
        linked += qualification_id is not None
        if qualification_id is None:
            unlinked_names.add(name)
        connection.execute(
            """INSERT INTO ncs_qualification_unit VALUES
            (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                f"{source['id']}:{line}", source["id"], line,
                code, name, qualification_id, clean(row["기준버전"]),
                clean(row["시험기관명"]), unit_code, clean(row["능력단위명"]),
                clean(row["능력단위유형코드"]), clean(row["능력단위유형명"]),
                number(row["최소훈련시간"], "minimum training hours", line),
                number(row["훈련기준시간합계"], "total training hours", line),
                number(row["필수능력단위기준시간"], "mandatory ability hours", line),
                number(row["선택능력단위기준시간"], "optional ability hours", line),
                number(row["직무기초능력기준시간"], "basic ability hours", line),
                json.dumps(row, ensure_ascii=False, sort_keys=True),
            ),
        )
        count += 1
    if count != source["rows"]:
        raise ValueError(f"NCS qualification unit row count changed: {count} != {source['rows']}")
    return {"rows": count, "linked_rows": linked, "unlinked_names": sorted(unlinked_names)}


def main() -> None:
    if not DB.exists():
        raise FileNotFoundError("catalog.sqlite3 is missing; run build_catalog.py first")
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    sources = {source["slug"]: source for source in manifest["datasets"]}
    if NCS_SLUG not in sources or STANDARD_SLUG not in sources:
        raise ValueError("Collect both study-support datasets first")

    connection = sqlite3.connect(DB, timeout=30)
    try:
        connection.execute("PRAGMA foreign_keys = ON")
        create_schema(connection)
        matches = unique_name_matches(connection)
        with connection:
            standard = import_standard(connection, sources[STANDARD_SLUG], matches)
            units = import_units(connection, sources[NCS_SLUG], matches)
        integrity = connection.execute("PRAGMA integrity_check").fetchone()[0]
        fk_count = len(connection.execute("PRAGMA foreign_key_check").fetchall())
        if integrity != "ok" or fk_count:
            raise RuntimeError(f"SQLite integrity failed: {integrity}; FK violations: {fk_count}")
        print(json.dumps({"training_standard": standard, "ncs_qualification_unit": units,
                          "integrity": integrity, "foreign_key_violations": fk_count},
                         ensure_ascii=False))
    finally:
        connection.close()


if __name__ == "__main__":
    main()
