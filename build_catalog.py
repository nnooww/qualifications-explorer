"""Build a searchable SQLite qualification catalog from official CSV snapshots.

Run collect_files.py first, then run: python build_catalog.py
Each row retains its source dataset and original CSV row number. The private
registration date is the date a qualification was registered, not the date a
person received a certificate.
"""

from __future__ import annotations

import csv
import json
import os
import sqlite3
from collections import defaultdict
from pathlib import Path


ROOT = Path(__file__).resolve().parent
RAW = ROOT / "raw"
OUTPUT = ROOT / "catalog.sqlite3"
TEMPORARY = ROOT / ".catalog.sqlite3.part"
TECHNICAL_GRADES = {
    "national_technical_engineer": "기술사",
    "national_technical_master": "기능장",
    "national_technical_article": "기사",
    "national_technical_industrial_article": "산업기사",
    "national_technical_craftsman": "기능사",
    "national_technical_office": "전문사무",
}
CATALOG_SLUGS = (
    "private_qualifications",
    "national_professional",
    *TECHNICAL_GRADES,
)


def clean(value: str | None) -> str | None:
    if value is None:
        return None
    value = value.strip()
    return value or None


def known_date(value: str | None) -> str | None:
    """Keep only actual ISO dates, omitting source labels such as 'not withdrawn'."""
    value = clean(value)
    return value if value and len(value) == 10 and value[4] == value[7] == "-" else None


def csv_rows(source: dict):
    path = ROOT / source["raw_path"]
    with path.open("r", encoding=source["encoding"], newline="") as handle:
        for line_number, row in enumerate(csv.DictReader(handle), start=2):
            yield line_number, row


def create_schema(connection: sqlite3.Connection) -> None:
    connection.executescript(
        """
        PRAGMA foreign_keys = ON;
        CREATE TABLE source_dataset (
            id TEXT PRIMARY KEY,
            title TEXT NOT NULL,
            provider TEXT NOT NULL,
            source_url TEXT NOT NULL,
            raw_path TEXT NOT NULL,
            retrieved_at_kst TEXT NOT NULL,
            source_modified_at TEXT,
            sha256 TEXT NOT NULL,
            raw_row_count INTEGER NOT NULL
        );
        CREATE TABLE qualification (
            id TEXT PRIMARY KEY,
            family TEXT NOT NULL CHECK (family IN
                ('private', 'national_professional', 'national_technical',
                 'public_certification')),
            name TEXT NOT NULL,
            grade TEXT,
            managing_body TEXT,
            ministry TEXT,
            status TEXT,
            registration_number TEXT,
            registered_on TEXT,
            withdrawn_on TEXT,
            cancelled_on TEXT,
            accredited TEXT,
            grade_accredited TEXT,
            overview TEXT,
            job_duties TEXT,
            website TEXT,
            related_law TEXT,
            source_id TEXT NOT NULL REFERENCES source_dataset(id),
            source_row INTEGER NOT NULL
        );
        CREATE TABLE qualification_detail (
            qualification_id TEXT NOT NULL REFERENCES qualification(id),
            label TEXT NOT NULL,
            content TEXT,
            source_row INTEGER NOT NULL,
            PRIMARY KEY (qualification_id, source_row)
        );
        CREATE INDEX qualification_name_idx ON qualification(name);
        CREATE INDEX qualification_family_name_idx ON qualification(family, name);
        CREATE INDEX qualification_registration_idx ON qualification(registration_number);
        CREATE INDEX qualification_body_idx ON qualification(managing_body);
        CREATE INDEX qualification_detail_label_idx ON qualification_detail(label);
        """
    )


def insert_source(connection: sqlite3.Connection, source: dict) -> None:
    connection.execute(
        """INSERT INTO source_dataset VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (
            source["id"], source["title"], source["provider"],
            source["source_url"], source["raw_path"],
            source["retrieved_at_kst"], source["source_modified_at"],
            source["sha256"], source["rows"],
        ),
    )


INSERT_QUALIFICATION = """
INSERT INTO qualification (
    id, family, name, grade, managing_body, ministry, status,
    registration_number, registered_on, withdrawn_on, cancelled_on,
    accredited, grade_accredited, overview, job_duties, website,
    related_law, source_id, source_row
) VALUES (
    :id, :family, :name, :grade, :managing_body, :ministry, :status,
    :registration_number, :registered_on, :withdrawn_on, :cancelled_on,
    :accredited, :grade_accredited, :overview, :job_duties, :website,
    :related_law, :source_id, :source_row
)
"""


def base_row(identifier: str, family: str, name: str, source: dict, line: int) -> dict:
    return {
        "id": identifier, "family": family, "name": name,
        "grade": None, "managing_body": None, "ministry": None,
        "status": None, "registration_number": None, "registered_on": None,
        "withdrawn_on": None, "cancelled_on": None, "accredited": None,
        "grade_accredited": None, "overview": None, "job_duties": None,
        "website": None, "related_law": None,
        "source_id": source["id"], "source_row": line,
    }


def import_private(connection: sqlite3.Connection, source: dict) -> int:
    count = 0
    for line, raw in csv_rows(source):
        registration_number = clean(raw["등록번호"])
        name = clean(raw["자격명"])
        if not registration_number or not name:
            raise ValueError(f"Private qualification missing ID or name at row {line}")
        # The source retains withdrawn/cancelled history; the public catalog
        # contains only registrations that are active in this snapshot.
        if clean(raw["현재상태"]) != "등록완료":
            continue
        row = base_row(f"P:{registration_number}", "private", name, source, line)
        row.update(
            grade=clean(raw["등급명"]),
            managing_body=clean(raw["자격관리기관"]),
            ministry=clean(raw["주무부처"]),
            status=clean(raw["현재상태"]),
            registration_number=registration_number,
            registered_on=known_date(raw["등록일자"]),
            withdrawn_on=known_date(raw["등록폐지공고일자"]),
            cancelled_on=known_date(raw["등록취소일자"]),
            accredited=clean(raw["공인여부"]),
            grade_accredited=clean(raw["등급공인여부"]),
            overview=clean(raw["자격개요(직무내용)"]),
            job_duties=clean(raw["등급별직무내용"]),
            website=clean(raw["기관홈페이지"]),
        )
        connection.execute(INSERT_QUALIFICATION, row)
        count += 1
    return count


def import_professional(connection: sqlite3.Connection, source: dict) -> int:
    count = 0
    for line, raw in csv_rows(source):
        name = clean(raw["자격명"])
        if not name:
            raise ValueError(f"National professional qualification missing name at row {line}")
        row = base_row(f"NP:{name}", "national_professional", name, source, line)
        row.update(
            grade=clean(raw["등급"]),
            managing_body=clean(raw["시행기관"]),
            ministry=clean(raw["소관부처"]),
            status="미운영" if clean(raw["비고"]) == "미운영" else None,
            website=clean(raw["시행기관홈페이지"]),
            related_law=clean(raw["관련법"]),
        )
        connection.execute(INSERT_QUALIFICATION, row)
        count += 1
    return count


def import_technical(connection: sqlite3.Connection, source: dict, grade: str) -> int:
    # The technical files contain one row per detail field, not one row per
    # qualification. Collapse by name while retaining every original field.
    grouped: dict[str, list[tuple[int, str, str | None]]] = defaultdict(list)
    for line, raw in csv_rows(source):
        name = clean(raw["종목명"])
        label = clean(raw["항목"])
        if not name or not label:
            raise ValueError(f"Technical qualification missing name or label at row {line}")
        grouped[name].append((line, label, clean(raw["내용"])))

    for name, details in grouped.items():
        identifier = f"NT:{grade}:{name}"
        fields = {label: content for _, label, content in details}
        row = base_row(identifier, "national_technical", name, source, details[0][0])
        row.update(
            grade=grade,
            managing_body=fields.get("실시기관명"),
            website=fields.get("실시기관 홈페이지"),
            overview=fields.get("개요"),
            job_duties=fields.get("수행직무"),
        )
        connection.execute(INSERT_QUALIFICATION, row)
        connection.executemany(
            "INSERT INTO qualification_detail VALUES (?, ?, ?, ?)",
            ((identifier, label, content, line) for line, label, content in details),
        )
    return len(grouped)


def build() -> None:
    manifest = json.loads((ROOT / "manifest.json").read_text(encoding="utf-8"))
    sources = {source["slug"]: source for source in manifest["datasets"]}
    missing = [slug for slug in CATALOG_SLUGS if slug not in sources]
    if missing:
        raise RuntimeError(f"Collect these sources first: {', '.join(missing)}")

    TEMPORARY.unlink(missing_ok=True)
    connection = sqlite3.connect(TEMPORARY)
    try:
        create_schema(connection)
        counts = {}
        with connection:
            for slug in CATALOG_SLUGS:
                insert_source(connection, sources[slug])
            counts["private"] = import_private(connection, sources["private_qualifications"])
            counts["national_professional"] = import_professional(
                connection, sources["national_professional"]
            )
            for slug, grade in TECHNICAL_GRADES.items():
                counts[grade] = import_technical(connection, sources[slug], grade)
        connection.execute("PRAGMA optimize")
        actual = connection.execute("SELECT COUNT(*) FROM qualification").fetchone()[0]
        expected = sum(counts.values())
        if actual != expected:
            raise AssertionError(f"Catalog count mismatch: {actual} != {expected}")
        print(json.dumps({"qualifications": actual, "by_source": counts}, ensure_ascii=False))
    finally:
        connection.close()
    os.replace(TEMPORARY, OUTPUT)


if __name__ == "__main__":
    build()
