"""Link official 1975–2025 national technical acquisition counts to current IDs.

The 2026 Q-Net statistical yearbook contains cumulative acquisition counts
through 2025 for examination and course-evaluation routes. One person can
acquire the same qualification via both routes, so use the larger route
count as a conservative lower bound on distinct holders. Counts at or below
1,000 here must NOT hide a qualification: 2026 acquisitions are absent.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sqlite3
from datetime import datetime, timedelta, timezone
from io import BytesIO
from pathlib import Path
from zipfile import ZipFile

from openpyxl import load_workbook

ROOT = Path(__file__).resolve().parent
ZIP = ROOT / "raw" / "qnet_2026_statistical_yearbook_excel.zip"
AUDIT = ROOT / "audit_acquisition_yearbook_2025.json"
SOURCE_ID = "qnet-statistical-yearbook-2026"
SOURCE_URL = (
    "https://www.q-net.or.kr/man004.do?ARTL_SEQ=5267526&BOARD_ID=Q001"
    "&gSite=Q&id=man00402&notiType=10"
)
DOUBLE_ACQUISITION_SOURCE_URL = "https://c.q-net.or.kr/cbq/introduce/faq.do"
EXPECTED_SHA256 = "fce954f3f55667f28e73b8f420f5d313e638e8b492b7b13ef4cc2bf875caeec7"
THRESHOLD = 1000
GRADE_SUFFIXES = {"기술사", "기능장", "기사", "산업기사", "기능사"}
SECTION = re.compile(r"^[A-Z]\.\s*(기사|산업기사|기능사)$")


def workbook_bytes(archive: ZipFile, marker: str) -> bytes:
    matches = [name for name in archive.namelist() if marker in name and name.endswith(".xlsx")]
    if len(matches) != 1:
        raise ValueError(f"Expected one yearbook workbook matching {marker!r}")
    return archive.read(matches[0])


def catalog_names(connection: sqlite3.Connection) -> dict[str, str]:
    rows = connection.execute(
        "SELECT id,name FROM qualification WHERE family='national_technical'"
    ).fetchall()
    names = {name: identifier for identifier, name in rows}
    if len(names) != len(rows):
        raise ValueError("National technical catalogue has duplicate names")
    return names


def read_mode(workbook: bytes, names: dict[str, str], *, mode: str) -> dict[str, dict]:
    wb = load_workbook(BytesIO(workbook), read_only=True, data_only=True)
    result: dict[str, dict] = {}
    try:
        sheets = wb.worksheets[:6] if mode == "exam" else wb.worksheets[:1]
        if len(sheets) != (6 if mode == "exam" else 1):
            raise ValueError(f"Unexpected {mode} workbook sheets")
        for sheet in sheets:
            grade = sheet.title.split("(")[1].split(")")[0] if mode == "exam" else None
            count_column = 11 if mode == "exam" else 7
            for line, row in enumerate(sheet.iter_rows(values_only=True), start=1):
                name = row[0] if row else None
                if mode == "process" and isinstance(name, str):
                    section = SECTION.fullmatch(name.strip())
                    if section:
                        grade = section[1]
                if (len(row) <= count_column or row[1] != "소계" or row[2] != "전체"
                        or not isinstance(row[count_column], (int, float))
                        or not isinstance(name, str) or name == "합계"):
                    continue
                count = row[count_column]
                if count < 0 or int(count) != count:
                    raise ValueError(f"Invalid acquisition count at {sheet.title}:{line}")
                candidates = [name]
                if grade in GRADE_SUFFIXES:
                    candidates.append(name + grade)
                matches = {names[candidate] for candidate in candidates if candidate in names}
                if len(matches) > 1:
                    raise ValueError(f"Ambiguous grade match at {sheet.title}:{line}")
                if not matches:
                    continue
                identifier = next(iter(matches))
                if identifier in result:
                    raise ValueError(f"Duplicate {mode} total for {identifier}")
                result[identifier] = {
                    "count": int(count), "sheet": sheet.title, "row": line,
                    "source_name": name, "grade": grade,
                }
    finally:
        wb.close()
    return result


def collect(connection: sqlite3.Connection) -> dict:
    sha256 = hashlib.sha256(ZIP.read_bytes()).hexdigest()
    if sha256 != EXPECTED_SHA256:
        raise ValueError("Official Q-Net Excel ZIP changed; review the source")
    names = catalog_names(connection)
    with ZipFile(ZIP) as archive:
        exam = read_mode(workbook_bytes(archive, " 2."), names, mode="exam")
        process = read_mode(workbook_bytes(archive, " 3."), names, mode="process")
    if len(exam) != 515 or len(process) != 137:
        raise ValueError(f"Yearbook structure/mapping changed: {len(exam)}, {len(process)}")
    evidence = []
    for identifier in sorted(set(exam) | set(process)):
        modes = {key: rows[identifier] for key, rows in (("exam", exam), ("process", process))
                 if identifier in rows}
        # Q-Net allows the same person to acquire the same grade through both
        # routes. Their sum can double-count that person; either route alone is
        # a lower bound on distinct holders of this qualification.
        lower_bound = max(mode["count"] for mode in modes.values())
        evidence.append({
            "qualification_id": identifier,
            "lower_bound_count": lower_bound,
            "period_end_year": 2025,
            "source_id": SOURCE_ID,
            "source_url": SOURCE_URL,
            "source_sha256": EXPECTED_SHA256,
            "verdict": ("over_1000_verified" if lower_bound > THRESHOLD
                        else "current_total_unknown"),
            "route_sum_count": sum(mode["count"] for mode in modes.values()),
            "breakdown": modes,
        })
    if (len(evidence) != 516
            or sum(row["verdict"] == "over_1000_verified" for row in evidence) != 352):
        raise ValueError("Unexpected number of matched or above-threshold records")
    matched_ids = {row["qualification_id"] for row in evidence}
    all_ids = set(names.values())
    return {
        "source_url": SOURCE_URL,
        "double_acquisition_source_url": DOUBLE_ACQUISITION_SOURCE_URL,
        "source_sha256": EXPECTED_SHA256,
        "period": "1975–2025 for examination route, 2015–2025 for course evaluation",
        "as_of_date_limit": "2025-12-31",
        "count_meaning": (
            "Larger of the examination and course-evaluation cumulative holder counts; "
            "a conservative lower bound for distinct holders, not a current total"
        ),
        "threshold": THRESHOLD,
        "matched_current_technical": len(evidence),
        "over_1000_verified": 352,
        "current_total_unknown_at_or_below_historical_threshold": 164,
        "unmatched_current_technical": len(all_ids - matched_ids),
        "excluded_now": 0,
        "unmatched_ids": sorted(all_ids - matched_ids),
        "evidence": evidence,
    }


def apply(connection: sqlite3.Connection, audit: dict) -> None:
    connection.execute("PRAGMA foreign_keys = ON")
    with connection:
        connection.execute("""
            INSERT INTO source_dataset
            (id,title,provider,source_url,raw_path,retrieved_at_kst,
             source_modified_at,sha256,raw_row_count)
            VALUES (?,?,?,?,?,?,?,?,?)
            ON CONFLICT(id) DO UPDATE SET
                title=excluded.title, provider=excluded.provider,
                source_url=excluded.source_url, raw_path=excluded.raw_path,
                retrieved_at_kst=excluded.retrieved_at_kst,
                source_modified_at=excluded.source_modified_at,
                sha256=excluded.sha256, raw_row_count=excluded.raw_row_count
        """, (
            SOURCE_ID, "2026 국가기술자격 통계연보(1975~2025)", "한국산업인력공단",
            SOURCE_URL, str(ZIP.relative_to(ROOT)).replace("\\", "/"),
            datetime.now(timezone(timedelta(hours=9))).isoformat(timespec="seconds"),
            "2026-06-25", EXPECTED_SHA256, len(audit["evidence"]),
        ))
        connection.execute("""
            CREATE TABLE IF NOT EXISTS qualification_acquisition_evidence (
                qualification_id TEXT PRIMARY KEY REFERENCES qualification(id),
                lower_bound_count INTEGER NOT NULL CHECK(lower_bound_count>=0),
                period_end_year INTEGER NOT NULL,
                source_id TEXT NOT NULL REFERENCES source_dataset(id),
                source_url TEXT NOT NULL,
                source_sha256 TEXT NOT NULL,
                verdict TEXT NOT NULL CHECK(verdict IN (
                    'over_1000_verified', 'current_total_unknown',
                    'at_or_below_1000_verified')),
                breakdown_json TEXT NOT NULL
            )
        """)
        connection.execute(
            "DELETE FROM qualification_acquisition_evidence WHERE source_id=?", (SOURCE_ID,)
        )
        connection.executemany("""
            INSERT INTO qualification_acquisition_evidence
            (qualification_id,lower_bound_count,period_end_year,source_id,
             source_url,source_sha256,verdict,breakdown_json)
            VALUES (?,?,?,?,?,?,?,?)
        """, [(
            row["qualification_id"], row["lower_bound_count"], row["period_end_year"],
            row["source_id"], row["source_url"], row["source_sha256"],
            row["verdict"], json.dumps(row["breakdown"], ensure_ascii=False),
        ) for row in audit["evidence"]])


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, default=ROOT / "catalog.sqlite3")
    parser.add_argument("--audit-output", type=Path, default=AUDIT)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    with sqlite3.connect(args.database, timeout=30) as connection:
        audit = collect(connection)
        if args.apply:
            apply(connection, audit)
    args.audit_output.write_text(
        json.dumps(audit, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(json.dumps({
        "applied": args.apply,
        "matched": audit["matched_current_technical"],
        "over_1000_verified": audit["over_1000_verified"],
        "unknown_current_total": audit["current_total_unknown_at_or_below_historical_threshold"],
        "unmatched": audit["unmatched_current_technical"],
        "excluded_now": audit["excluded_now"],
    }))


if __name__ == "__main__":
    main()
