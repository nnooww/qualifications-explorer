"""Keep the national technical catalog aligned with the law effective in 2026.

Run after augment_qnet_catalog.py and build_study_sources.py. The audit JSON
comes from audit_current_law_2026.py and retains each legal name's PDF row.
Q-Net's legacy list also contains historical codes; these are removed only
after the audit confirms they are absent from the applicable law and have no
2026 exam or other linked records.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
from pathlib import Path


ROOT = Path(__file__).resolve().parent
DB = ROOT / "catalog.sqlite3"
AUDIT = ROOT / "audit_current_law_2026.json"
PDF = ROOT / "raw" / "current_technical_law_2026.pdf"
SOURCE_ID = "national-technical-law-2026"
DEPENDENT_TABLES = (
    "qualification_detail", "exam_event", "training_standard", "ncs_qualification_unit"
)


def load_audit() -> dict:
    data = json.loads(AUDIT.read_text(encoding="utf-8"))
    if data["expected_count"] != 541 or data["extracted_count"] != 541:
        raise ValueError("The applicable 2026 law must contain 541 qualifications")
    if data["expected_by_grade"] != data["extracted_by_grade"]:
        raise ValueError("The grade totals do not match the official PDF")
    if hashlib.sha256(PDF.read_bytes()).hexdigest() != data["source_sha256"]:
        raise ValueError("The official PDF hash changed; rerun the law audit")
    audit = data["audit"]
    exact = audit["qnet_exact_matches"]
    equivalent = audit["qnet_equivalent_matches"]
    obsolete = audit["qnet_not_in_current_law"]
    missing = audit["law_without_qnet"]
    mapped_codes = [item["qnet_code"] for item in [*exact, *equivalent, *obsolete]]
    mapped_indexes = [item["law_index"] for item in [*exact, *equivalent, *missing]]
    if len(mapped_codes) != len(set(mapped_codes)) or len(mapped_indexes) != len(set(mapped_indexes)):
        raise ValueError("Duplicate Q-Net code or law row in audit")
    if len(mapped_indexes) != len(data["records"]):
        raise ValueError("The audit does not account for every 2026 law row")
    if any(item["scheduled_2026"] for item in obsolete):
        raise ValueError("A code marked obsolete has a 2026 exam schedule")
    return data


def upsert_source(connection: sqlite3.Connection, data: dict) -> None:
    connection.execute(
        """INSERT INTO source_dataset
            (id, title, provider, source_url, raw_path, retrieved_at_kst,
             source_modified_at, sha256, raw_row_count)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
           ON CONFLICT(id) DO UPDATE SET
             title=excluded.title, provider=excluded.provider,
             source_url=excluded.source_url, raw_path=excluded.raw_path,
             retrieved_at_kst=excluded.retrieved_at_kst,
             source_modified_at=excluded.source_modified_at,
             sha256=excluded.sha256, raw_row_count=excluded.raw_row_count""",
        (SOURCE_ID, "2026년 적용 국가기술자격법 시행규칙 별표 2",
         "고용노동부·국가법령정보센터", data["source_url"],
         "raw/current_technical_law_2026.pdf", data["retrieved_at_kst"],
         "2025-09-01", data["source_sha256"], 541),
    )


def apply() -> dict:
    data = load_audit()
    audit = data["audit"]
    expected_codes = {item["qnet_code"] for group in (
        "qnet_exact_matches", "qnet_equivalent_matches", "qnet_not_in_current_law"
    ) for item in audit[group]}
    retained_codes = expected_codes - {
        item["qnet_code"] for item in audit["qnet_not_in_current_law"]
    }

    connection = sqlite3.connect(DB)
    connection.execute("PRAGMA foreign_keys = ON")
    try:
        actual_codes = {row[0] for row in connection.execute(
            "SELECT qnet_code FROM qnet_catalog_map WHERE family='national_technical'"
        )}
        if actual_codes not in (expected_codes, retained_codes):
            raise ValueError("Q-Net technical codes differ from the reviewed law audit")

        removed = 0
        added = 0
        with connection:
            upsert_source(connection, data)
            for item in audit["qnet_not_in_current_law"]:
                identifier = item["qualification_id"]
                code = item["qnet_code"]
                if code not in actual_codes:
                    continue
                for table in DEPENDENT_TABLES:
                    if connection.execute(
                        f"SELECT 1 FROM {table} WHERE qualification_id=? LIMIT 1", (identifier,)
                    ).fetchone():
                        raise ValueError(f"Historical code {code} still has {table} records")
                connection.execute(
                    "DELETE FROM qnet_catalog_map WHERE qnet_code=? AND qualification_id=?",
                    (code, identifier),
                )
                result = connection.execute(
                    "DELETE FROM qualification WHERE id=? AND family='national_technical'",
                    (identifier,),
                )
                if result.rowcount != 1:
                    raise ValueError(f"Could not remove reviewed historical code {code}")
                removed += 1

            for item in audit["law_without_qnet"]:
                identifier = f"LAW2026:{item['law_index']}"
                result = connection.execute(
                    """INSERT OR IGNORE INTO qualification
                        (id, family, name, grade, source_id, source_row)
                       VALUES (?, 'national_technical', ?, ?, ?, ?)""",
                    (identifier, item["display_name"], item["grade"],
                     SOURCE_ID, item["law_index"]),
                )
                added += result.rowcount

        technical_count = connection.execute(
            "SELECT COUNT(*) FROM qualification WHERE family='national_technical'"
        ).fetchone()[0]
        if technical_count != 541:
            raise AssertionError(f"Expected 541 current technical records, found {technical_count}")
        if connection.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise AssertionError("SQLite integrity check failed")
        if connection.execute("PRAGMA foreign_key_check").fetchone():
            raise AssertionError("SQLite foreign key check failed")
        return {"removed_historical_qnet": removed, "added_current_law": added,
                "current_national_technical": technical_count}
    finally:
        connection.close()


if __name__ == "__main__":
    print(json.dumps(apply(), ensure_ascii=False))
