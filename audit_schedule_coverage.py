"""Report visible qualifications with an exact future day or a preliminary window.

This audits saved dates only. Q-Net qualifications without a saved date may
still receive a date from the official API when searched.
"""

from __future__ import annotations

import json
import sqlite3
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path

from web.search_index import visible_qualification_sql


ROOT = Path(__file__).resolve().parent
DATABASE = ROOT / "catalog.sqlite3"
KST = timezone(timedelta(hours=9))


def future_evidence_ids(connection: sqlite3.Connection,
                        today: str) -> tuple[set[str], set[str]]:
    """Keep Q-Net preannouncement ranges out of the exact-date count."""
    rows = connection.execute("""
        SELECT DISTINCT qualification_id,
            CASE WHEN schedule_year_basis='official_preannouncement_window'
                  OR (source_id='qnet-2027-professional-preannouncement'
                      AND phase_raw='종목별 분산 시행기간')
                 THEN 1 ELSE 0 END AS preliminary
        FROM exam_event
        WHERE qualification_id IS NOT NULL AND exam_start IS NOT NULL
          AND COALESCE(exam_end,exam_start)>=?
          AND (exam_end IS NULL OR exam_end>=exam_start)
          AND (result_date IS NULL OR result_date>=exam_start)
    """, (today,))
    exact_ids: set[str] = set()
    preliminary_ids: set[str] = set()
    for identifier, preliminary in rows:
        (preliminary_ids if preliminary else exact_ids).add(identifier)
    return exact_ids, preliminary_ids - exact_ids


def audit() -> dict:
    today = datetime.now(KST).date().isoformat()
    with sqlite3.connect(DATABASE) as connection:
        visible = connection.execute(f"""
            SELECT q.id, q.name, q.family, q.managing_body
            FROM qualification q
            WHERE {visible_qualification_sql(connection)}
        """).fetchall()
        qnet_ids = {row[0] for row in connection.execute(
            "SELECT qualification_id FROM qnet_catalog_map"
        )}
        future_ids, preliminary_only_ids = future_evidence_ids(connection, today)
    counts: dict[str, Counter] = defaultdict(Counter)
    missing_national = []
    for identifier, name, family, body in visible:
        bucket = (
            "private" if family == "private"
            else "public_certification" if family == "public_certification"
            else "qnet" if identifier in qnet_ids
            else "national_non_qnet"
        )
        counts[bucket]["visible"] += 1
        if identifier in future_ids:
            counts[bucket]["saved_future_exam"] += 1
        else:
            counts[bucket]["without_saved_future_exam"] += 1
            if identifier in preliminary_only_ids:
                counts[bucket]["preliminary_window_only"] += 1
            else:
                counts[bucket]["without_future_exam_or_window"] += 1
            if bucket in {"qnet", "national_non_qnet"}:
                missing_national.append({
                    "id": identifier, "name": name, "family": family,
                    "managing_body": body,
                    "preliminary_window_only": identifier in preliminary_only_ids,
                })
    return {
        "as_of_kst": datetime.now(KST).isoformat(timespec="seconds"),
        "meaning": (
            "saved_future_exam counts published individual future exam days, not preliminary "
            "multi-day windows. preliminary_window_only is a subset of "
            "without_saved_future_exam; without_future_exam_or_window is the remainder. "
            "Q-Net live API may supply additional dates on search. Visible registrations are not a completion denominator "
            "because a fixed future date may be unpublished or unavailable."
        ),
        "visible_qualifications": sum(family != "public_certification"
                                      for _, _, family, _ in visible),
        "visible_certification_exams": sum(family == "public_certification"
                                            for _, _, family, _ in visible),
        "visible_items": len(visible),
        "by_source_scope": {key: dict(value) for key, value in sorted(counts.items())},
        "national_without_saved_future_exam": missing_national,
    }


if __name__ == "__main__":
    result = audit()
    output = ROOT / "schedule_coverage_audit.json"
    output.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({key: value for key, value in result.items()
                      if key != "national_without_saved_future_exam"},
                     ensure_ascii=False, indent=2))
    print(f"National missing IDs: {len(result['national_without_saved_future_exam'])} in {output}")
