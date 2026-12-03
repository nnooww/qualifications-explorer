"""Audit and optionally fill the two 2027 기술사 면접 application windows.

The usual registration_start/end pair holds only the first official window.
online_registration_raw preserves both disjoint windows, without implying that
applications are open in the gap. The field is used as a generic raw display
slot here; the official notice does not distinguish online from offline.

    python fill_2027_technologist_oral_registration.py
    python fill_2027_technologist_oral_registration.py --import
"""

from __future__ import annotations

import argparse
import json
import sqlite3
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import fitz

from build_2027_other_grades import (
    DB,
    PDF,
    SOURCE_ID,
    SOURCE_PAGE,
    high_schedule_dates,
    source_document,
)


AUDIT = Path(__file__).resolve().parent / "audit_2027_technologist_oral_registration_20261201.json"
QUALIFICATION_ID = "NT:기술사:정보관리기술사"
ROUNDS = (141, 142, 143)


def plans(connection: sqlite3.Connection) -> tuple[list[dict], dict]:
    source = source_document()  # pins the original official PDF to its reviewed SHA-256
    with fitz.open(PDF) as document:
        dates = high_schedule_dates(document)["기술사"]
    source_row = connection.execute(
        "SELECT source_url, raw_path, sha256 FROM source_dataset WHERE id=?", (SOURCE_ID,)
    ).fetchone()
    if not source_row or source_row["source_url"] != SOURCE_PAGE:
        raise ValueError("2027 기술사 official source URL changed")
    if source_row["sha256"] != source["sha256"] or source_row["raw_path"] != "raw/2027_national_technical_exam_plan_full.pdf":
        raise ValueError("2027 기술사 official source PDF digest or path changed")

    result = []
    for number in ROUNDS:
        row_id = f"{SOURCE_ID}:{QUALIFICATION_ID}:{number}:practical_or_oral"
        row = connection.execute("SELECT * FROM exam_event WHERE id=?", (row_id,)).fetchone()
        if not row:
            raise ValueError(f"Missing exact 2027 기술사 면접 event: {row_id}")
        if (row["source_id"] != SOURCE_ID or row["qualification_id"] != QUALIFICATION_ID
                or row["phase"] != "practical_or_oral" or row["schedule_year"] != "2027"):
            raise ValueError(f"Event identity changed: {row_id}")
        if not row["source_record_url"].startswith("https://www.moel.go.kr/common/downloadFile.do?"):
            raise ValueError(f"Event source URL changed: {row_id}")

        official = dates[number]["practical_or_oral"]
        first_start, first_end = official["registration"]
        raw = official["registration_raw"]
        if (row["exam_start"], row["exam_end"], row["result_date"]) != (
                *official["exam"], official["results"][0]):
            raise ValueError(f"Event exam/result dates no longer match official round {number}")
        if (row["registration_start"], row["registration_end"]) not in (
                (None, None), (first_start, first_end)):
            raise ValueError(f"Existing registration pair conflicts with official round {number}")
        if row["online_registration_raw"] not in (None, raw):
            raise ValueError(f"Existing raw registration conflicts with official round {number}")
        payload = json.loads(row["raw_payload_json"] or "{}")
        payload["registration_periods"] = official["registration_periods"]
        payload["registration_source_page"] = 8
        result.append({
            "id": row_id,
            "round": number,
            "source_record_url": row["source_record_url"],
            "exam_start": row["exam_start"],
            "exam_end": row["exam_end"],
            "result_date": row["result_date"],
            "before": {
                "registration_start": row["registration_start"],
                "registration_end": row["registration_end"],
                "online_registration_raw": row["online_registration_raw"],
            },
            "proposed": {
                "registration_start": first_start,
                "registration_end": first_end,
                "online_registration_raw": raw,
                "registration_periods": official["registration_periods"],
            },
            "raw_payload_json": json.dumps(payload, ensure_ascii=False, sort_keys=True),
        })
    return result, source


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--import", dest="do_import", action="store_true")
    parser.add_argument("--audit-output", type=Path, default=AUDIT)
    args = parser.parse_args()
    uri = DB.as_uri() + ("?mode=rw" if args.do_import else "?mode=ro")
    connection = sqlite3.connect(uri, uri=True, timeout=30)
    connection.row_factory = sqlite3.Row
    try:
        changes, source = plans(connection)
        if args.do_import:
            connection.execute("BEGIN IMMEDIATE")
            for change in changes:
                update = connection.execute(
                    """UPDATE exam_event SET registration_start=?, registration_end=?,
                       online_registration_raw=?, raw_payload_json=? WHERE id=?""",
                    (
                        change["proposed"]["registration_start"],
                        change["proposed"]["registration_end"],
                        change["proposed"]["online_registration_raw"],
                        change["raw_payload_json"],
                        change["id"],
                    ),
                )
                if update.rowcount != 1:
                    raise ValueError(f"Update affected {update.rowcount} rows: {change['id']}")
            connection.commit()
        report = {
            "checked_at_kst": datetime.now(ZoneInfo("Asia/Seoul")).isoformat(timespec="seconds"),
            "source_url": SOURCE_PAGE,
            "source_pdf": str(PDF),
            "source_sha256": source["sha256"],
            "qualification_id": QUALIFICATION_ID,
            "target_count": len(changes),
            "imported": args.do_import,
            "events": [{key: value for key, value in change.items() if key != "raw_payload_json"}
                       for change in changes],
        }
        args.audit_output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n",
                                     encoding="utf-8")
        print(json.dumps({"target_count": len(changes), "imported": args.do_import,
                          "audit_output": str(args.audit_output)}, ensure_ascii=True))
    finally:
        connection.close()


if __name__ == "__main__":
    main()
