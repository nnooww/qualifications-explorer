"""List current private qualifications with high reported annual acquisitions and no saved future exam.

The PQI annual report is a research priority signal, not a cumulative total or
proof that a qualification should be included or excluded by the 1,000-person
rule. A missing saved date does not mean that no examination is offered.
"""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path


ROOT = Path(__file__).resolve().parent
DATABASE = ROOT / "catalog.sqlite3"
OUTPUT = ROOT / "private_schedule_priority_audit.json"
KST = timezone(timedelta(hours=9))


def audit() -> dict:
    now = datetime.now(KST)
    today = now.date().isoformat()
    with sqlite3.connect(DATABASE) as connection:
        future_ids = {row[0] for row in connection.execute(
            "SELECT DISTINCT qualification_id FROM exam_event "
            "WHERE qualification_id IS NOT NULL AND exam_start IS NOT NULL "
            "AND COALESCE(exam_end,exam_start)>=? "
            "AND (exam_end IS NULL OR exam_end>=exam_start) "
            "AND (result_date IS NULL OR result_date>=exam_start)",
            (today,),
        )}
        rows = connection.execute("""
            SELECT q.id, q.name, q.managing_body, q.website,
                   p.annual_reported_count
            FROM private_acquisition_evidence p
            JOIN qualification q ON q.id=p.qualification_id
            WHERE q.family='private' AND q.status='등록완료'
              AND p.annual_reported_count>1000
            ORDER BY p.annual_reported_count DESC, q.id
        """).fetchall()
    missing = [
        {"id": identifier, "name": name, "managing_body": body,
         "website": website, "reported_acquisitions_2025": annual}
        for identifier, name, body, website, annual in rows
        if identifier not in future_ids
    ]
    return {
        "as_of_kst": now.isoformat(timespec="seconds"),
        "meaning": "PQI-reported 2025 acquisitions >1,000; no saved future exam date. Annual counts do not determine the cumulative 1,000-person exclusion.",
        "high_annual_reported": len(rows),
        "high_annual_without_saved_future_exam": len(missing),
        "items": missing,
    }


if __name__ == "__main__":
    result = audit()
    OUTPUT.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({key: value for key, value in result.items() if key != "items"},
                     ensure_ascii=False, indent=2))
