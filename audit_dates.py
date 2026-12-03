"""Flag contradictory exam dates without changing the official source values."""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path


ROOT = Path(__file__).resolve().parent
DB = ROOT / "catalog.sqlite3"
OUTPUT = ROOT / "quality_issues.json"


def main() -> None:
    connection = sqlite3.connect(DB)
    connection.row_factory = sqlite3.Row
    try:
        issues = []
        checks = [
            ("exam_end_before_start", "exam_end IS NOT NULL AND exam_start IS NOT NULL AND exam_end < exam_start"),
            ("registration_end_before_start", "registration_end IS NOT NULL AND registration_start IS NOT NULL AND registration_end < registration_start"),
            ("result_before_exam", "result_date IS NOT NULL AND exam_start IS NOT NULL AND result_date < exam_start"),
        ]
        for code, condition in checks:
            for row in connection.execute(
                "SELECT id, source_id, source_row, qualification_name, phase, "
                "registration_start, registration_end, exam_start, exam_end, "
                "result_date FROM exam_event WHERE " + condition
            ):
                issues.append({"code": code, **dict(row)})
        report = {
            "generated_at_kst": datetime.now(timezone(timedelta(hours=9))).isoformat(timespec="seconds"),
            "issue_count": len(issues),
            "issues": issues,
        }
        OUTPUT.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(f"Flagged {len(issues)} date issues for manual review")
    finally:
        connection.close()


if __name__ == "__main__":
    main()
