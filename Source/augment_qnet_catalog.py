"""Connect the official Q-Net code list to the qualification catalog.

Run after qnet_manifest.json is complete: python augment_qnet_catalog.py
Exact name within the same national qualification family is the only automatic
match. Q-Net's broad '기사' series also covers 산업기사 and 전문사무, so a series/grade
difference is recorded for review but does not block a unique exact-name match.
"""

from __future__ import annotations

import hashlib
import json
import re
import sqlite3
import unicodedata
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path


ROOT = Path(__file__).resolve().parent
DB = ROOT / "catalog.sqlite3"
JSONL = ROOT / "raw" / "qnet_catalog.jsonl"
MANIFEST = ROOT / "qnet_manifest.json"
SOURCE_ID = "qnet-catalog"
API_URL = "http://openapi.q-net.or.kr/api/service/rest/InquiryListNationalQualifcationSVC/getList"
SOURCE_PAGE = "https://www.data.go.kr/data/15003024/openapi.do"
KST = timezone(timedelta(hours=9))


def normalized_name(value: str) -> str:
    return re.sub(r"[^\w]", "", unicodedata.normalize("NFKC", value)).casefold()


def family_for(code: str) -> str:
    if code == "T":
        return "national_technical"
    if code == "S":
        return "national_professional"
    raise ValueError(f"Unknown Q-Net qualification type: {code}")


def grade_check(family: str, series: str | None, existing_grade: str | None) -> str:
    if family != "national_technical":
        return "not_applicable"
    if series == existing_grade:
        return "same"
    if series == "기사" and existing_grade in ("산업기사", "전문사무"):
        return "broader_qnet_series"
    return "needs_review"


def qnet_only_grade(family: str, name: str, series: str | None) -> str | None:
    if family != "national_technical":
        return None
    if series != "기사":
        return series
    if name.endswith("산업기사"):
        return "산업기사"
    if name.endswith("기사"):
        return "기사"
    # '기사' is a broad Q-Net series. For a name without a grade suffix,
    # retain the series only in qnet_catalog_map rather than invent a grade.
    return None


def load_snapshot() -> tuple[list[dict], str, str]:
    if not MANIFEST.exists() or not JSONL.exists():
        raise FileNotFoundError("Complete qnet_manifest.json and qnet_catalog.jsonl are required")
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    raw_bytes = JSONL.read_bytes()
    if not raw_bytes.endswith(b"\n"):
        raise ValueError("Q-Net JSONL appears incomplete (no final newline)")
    rows = [json.loads(line) for line in raw_bytes.decode("utf-8").splitlines() if line.strip()]
    if not rows:
        raise ValueError("Q-Net catalog JSONL is empty")
    codes = [row.get("jmcd") for row in rows]
    if any(not code for code in codes) or len(codes) != len(set(codes)):
        raise ValueError("Q-Net catalog codes are missing or duplicated")
    for index, row in enumerate(rows, start=1):
        if not row.get("jmfldnm") or row.get("qualgbcd") not in ("T", "S"):
            raise ValueError(f"Q-Net catalog row {index} lacks name or recognized type")
    # The manifest is published after collection. Its structure may evolve, so
    # the JSONL's own hash, row validity and final newline are checked here.
    if not isinstance(manifest, dict):
        raise ValueError("qnet_manifest.json must contain an object")
    digest = hashlib.sha256(raw_bytes).hexdigest()
    retrieved = (
        manifest.get("catalog_retrieved_at_kst")
        or manifest.get("retrieved_at_kst")
        or manifest.get("generated_at_kst")
    )
    if not retrieved:
        retrieved = datetime.fromtimestamp(JSONL.stat().st_mtime, KST).isoformat(timespec="seconds")
    return rows, digest, str(retrieved)


def create_schema(connection: sqlite3.Connection) -> None:
    connection.executescript(
        """
        CREATE TABLE IF NOT EXISTS qnet_catalog_map (
            qnet_code TEXT PRIMARY KEY,
            qualification_id TEXT NOT NULL REFERENCES qualification(id),
            family TEXT NOT NULL,
            qnet_name TEXT NOT NULL,
            qnet_qualgbcd TEXT NOT NULL,
            qnet_series_code TEXT,
            qnet_series_name TEXT,
            grade_check TEXT NOT NULL,
            match_method TEXT NOT NULL,
            same_family_candidate_count INTEGER NOT NULL,
            possible_duplicate_ids_json TEXT NOT NULL,
            source_id TEXT NOT NULL REFERENCES source_dataset(id),
            source_row INTEGER NOT NULL,
            source_record_url TEXT NOT NULL,
            raw_payload_json TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS qnet_catalog_map_qualification_idx
            ON qnet_catalog_map(qualification_id);
        CREATE INDEX IF NOT EXISTS qnet_catalog_map_family_name_idx
            ON qnet_catalog_map(family, qnet_name);
        """
    )


def upsert_source(connection: sqlite3.Connection, count: int, sha256: str,
                  retrieved_at: str) -> None:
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
            SOURCE_ID, "Q-Net 국가자격 종목 목록 초기 스냅샷",
            "한국산업인력공단", SOURCE_PAGE, "raw/qnet_catalog.jsonl",
            retrieved_at, None, sha256, count,
        ),
    )


INSERT_QNET_QUALIFICATION = """
INSERT INTO qualification (
    id, family, name, grade, managing_body, ministry, status,
    registration_number, registered_on, withdrawn_on, cancelled_on,
    accredited, grade_accredited, overview, job_duties, website,
    related_law, source_id, source_row
) VALUES (?, ?, ?, ?, NULL, NULL, NULL, NULL, NULL, NULL, NULL,
          NULL, NULL, NULL, NULL, NULL, NULL, ?, ?)
ON CONFLICT(id) DO UPDATE SET
    family=excluded.family,
    name=excluded.name,
    grade=excluded.grade,
    source_id=excluded.source_id,
    source_row=excluded.source_row
"""


def repoint_qualification_references(
    connection: sqlite3.Connection, old_id: str, new_id: str
) -> int:
    """Move every dependent FK before retiring a superseded Q-Net-only row."""
    moved = 0
    tables = connection.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
    ).fetchall()
    for (table,) in tables:
        for foreign_key in connection.execute(f'PRAGMA foreign_key_list("{table}")'):
            _id, _seq, referenced_table, column, referenced_column, *_rest = foreign_key
            if referenced_table != "qualification" or referenced_column != "id":
                continue
            safe_table = '"' + table.replace('"', '""') + '"'
            safe_column = '"' + column.replace('"', '""') + '"'
            result = connection.execute(
                f"UPDATE {safe_table} SET {safe_column} = ? WHERE {safe_column} = ?",
                (new_id, old_id),
            )
            moved += result.rowcount
    return moved


def build() -> None:
    rows, digest, retrieved_at = load_snapshot()
    if not DB.exists():
        raise FileNotFoundError("catalog.sqlite3 is missing; run build_catalog.py first")
    connection = sqlite3.connect(DB)
    try:
        connection.execute("PRAGMA foreign_keys = ON")
        create_schema(connection)
        stats = Counter()
        with connection:
            # Rebuild only the derived code map. Deterministic QN IDs survive a
            # refresh, so study and exam rows referencing them remain linked.
            connection.execute("DELETE FROM qnet_catalog_map")
            upsert_source(connection, len(rows), digest, retrieved_at)

            by_exact = defaultdict(list)
            by_normalized = defaultdict(list)
            for identifier, family, name, grade in connection.execute(
                "SELECT id, family, name, grade FROM qualification "
                "WHERE family IN ('national_technical', 'national_professional') "
                "AND source_id <> ?",
                (SOURCE_ID,),
            ):
                candidate = (identifier, grade)
                by_exact[(family, name)].append(candidate)
                by_normalized[(family, normalized_name(name))].append(candidate)

            for line, raw in enumerate(rows, start=1):
                code = raw["jmcd"]
                name = raw["jmfldnm"]
                family = family_for(raw["qualgbcd"])
                series = raw.get("seriesnm")
                candidates = by_exact[(family, name)]
                possible = [
                    identifier for identifier, _grade in
                    by_normalized[(family, normalized_name(name))]
                    if identifier not in {item[0] for item in candidates}
                ]
                if len(candidates) == 1:
                    qualification_id, existing_grade = candidates[0]
                    match_method = "exact_family_name"
                    grade_result = grade_check(family, series, existing_grade)
                    stats["matched_exact"] += 1
                    superseded_id = f"QN:{raw['qualgbcd']}:{code}"
                    if connection.execute(
                        "SELECT 1 FROM qualification WHERE id = ? AND source_id = ?",
                        (superseded_id, SOURCE_ID),
                    ).fetchone():
                        stats["repointed_dependent_rows"] += repoint_qualification_references(
                            connection, superseded_id, qualification_id
                        )
                        connection.execute(
                            "DELETE FROM qualification WHERE id = ?", (superseded_id,)
                        )
                else:
                    qualification_id = f"QN:{raw['qualgbcd']}:{code}"
                    match_method = (
                        "created_possible_duplicate" if candidates or possible
                        else "created_qnet_only"
                    )
                    grade_result = "not_compared"
                    if candidates:
                        possible.extend(identifier for identifier, _grade in candidates)
                    connection.execute(
                        INSERT_QNET_QUALIFICATION,
                        (
                            qualification_id, family, name,
                            qnet_only_grade(family, name, series), SOURCE_ID, line,
                        ),
                    )
                    stats["created_qnet_only"] += 1
                    if possible:
                        stats["created_possible_duplicate"] += 1
                stats[f"grade_check:{grade_result}"] += 1
                connection.execute(
                    """INSERT INTO qnet_catalog_map (
                        qnet_code, qualification_id, family, qnet_name,
                        qnet_qualgbcd, qnet_series_code, qnet_series_name,
                        grade_check, match_method, same_family_candidate_count,
                        possible_duplicate_ids_json, source_id, source_row,
                        source_record_url, raw_payload_json
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (
                        code, qualification_id, family, name, raw["qualgbcd"],
                        raw.get("seriescd"), series, grade_result, match_method,
                        len(candidates), json.dumps(sorted(set(possible)), ensure_ascii=False),
                        SOURCE_ID, line, API_URL,
                        json.dumps(raw, ensure_ascii=False, sort_keys=True),
                    ),
                )

            if connection.execute("SELECT 1 FROM sqlite_master WHERE name='exam_event'").fetchone():
                connection.execute(
                    """UPDATE exam_event
                       SET qualification_id = (
                           SELECT qualification_id FROM qnet_catalog_map
                           WHERE qnet_code = exam_event.qualification_code
                             AND family = CASE exam_event.qualification_type
                                 WHEN 'T' THEN 'national_technical'
                                 WHEN 'S' THEN 'national_professional'
                                 ELSE family END
                       )
                     WHERE qualification_code IS NOT NULL
                       AND source_id = 'qnet-legacy-2026'"""
                )
        mapped = connection.execute("SELECT COUNT(*) FROM qnet_catalog_map").fetchone()[0]
        qualification_count = connection.execute("SELECT COUNT(*) FROM qualification").fetchone()[0]
        linked_events = 0
        if connection.execute("SELECT 1 FROM sqlite_master WHERE name='exam_event'").fetchone():
            linked_events = connection.execute(
                "SELECT COUNT(*) FROM exam_event WHERE source_id='qnet-legacy-2026' "
                "AND qualification_id IS NOT NULL"
            ).fetchone()[0]
        if mapped != len(rows):
            raise AssertionError(f"Q-Net mapping count mismatch: {mapped} != {len(rows)}")
        print(json.dumps({
            "qnet_codes": mapped,
            "qualification_total": qualification_count,
            "linked_qnet_exam_events": linked_events,
            "counts": dict(stats),
        }, ensure_ascii=False, sort_keys=True))
    finally:
        connection.close()


if __name__ == "__main__":
    build()
