"""Recheck saved private exams against the agreed distinct-acquirer gate.

This audit is read only.  Annual/grade figures are never added to prove that
more than 1,000 distinct people acquired a single registered qualification.
"""

from __future__ import annotations

import hashlib
import json
import re
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

from bs4 import BeautifulSoup
from web.search_index import visible_qualification_sql


ROOT = Path(__file__).resolve().parent
OUTPUT = ROOT / "audit_private_existing_threshold_20261206_agent.json"
SOURCES = {
    "P:2010-0402": {
        "url": "https://www.pqi.or.kr/inf/qul/infQulBasDetail.do?qulId=2209",
        "path": "raw/private_existing_threshold_20261206_agent/pqi_2010-0402.html",
        "sha256": "35af30f6a0f5217c2bcefe090b7dc49af23fb867f05a5e02d46d309bff2a7b15",
        "importer": "import_kmaa_2027.py",
    },
    "P:2012-0277": {
        "url": "https://www.pqi.or.kr/inf/qul/infQulBasDetail.do?qulId=4852",
        "path": "raw/economics_2026_dec_mk_teen_pqi_20261205.html",
        "sha256": "8ef2734a960091c266f11f435e97748b724ec516d8e8ed7be34670013e3b0d7a",
        "importer": "import_economics_tests_2026_dec.py",
    },
    "P:2009-0203": {
        "url": "https://www.pqi.or.kr/inf/qul/infQulBasDetail.do?qulId=1125",
        "path": "raw/private_existing_threshold_20261206_agent/pqi_2009-0203.html",
        "sha256": "7e0911b9cf85e4b3be09a97d2c2e9bab7ad242a4e1075e0c1fd66a70b2060f36",
        "importer": "import_aiot_2026_dec13.py",
    },
    "P:2011-0713": {
        "url": "https://www.pqi.or.kr/inf/qul/infQulBasDetail.do?qulId=3618",
        "path": "raw/private_existing_threshold_20261206_agent/pqi_2011-0713.html",
        "sha256": "f745f13bead934c6c3c36d4325c2a937f74f28ba81295293c4ecb1498348cf45",
        "importer": "import_kie_privacy_2026_2027.py",
    },
    "P:2021-000946": {
        "url": "https://www.pqi.or.kr/inf/qul/infQulBasDetail.do?qulId=81014",
        "path": "raw/pqi_aide_acquisition_20261203.html",
        "sha256": "36796e96761633446055311e558809cb954e6024425dc042f31d437ec02032ad",
        "importer": "import_aide_2026_2027.py",
    },
    "P:2008-0202": {
        "url": "https://www.pqi.or.kr/inf/qul/infQulBasDetail.do?qulId=337",
        "path": "raw/private_existing_threshold_20261206_agent/pqi_2008-0202.html",
        "sha256": "6a3cd1f1cbf9eb8bc1d947af0be45e727c18f5a2f3b5eaf2020aabdf834a9d13",
        "importer": "apply_kkf_cumulative_2024_2025.py",
    },
    "P:2008-0203": {
        "url": "https://www.pqi.or.kr/inf/qul/infQulBasDetail.do?qulId=338",
        "path": "raw/private_existing_threshold_20261206_agent/pqi_2008-0203.html",
        "sha256": "0884668a5c9a5c49dabd9185c9fd5b3bec3c63fb31a6646675f3b6cf29626b63",
        "importer": "apply_kkf_cumulative_2024_2025.py",
    },
    "P:2017-004402": {
        "url": "https://www.pqi.or.kr/inf/qul/infQulBasDetail.do?qulId=47214",
        "path": "raw/private_existing_threshold_20261206_agent/pqi_2017-004402.html",
        "sha256": "75758327c19432724945003dca84d1299ffc29a9133e062434fd2da482f289a7",
        "importer": "apply_kkf_cumulative_2024_2025.py",
    },
}


def acquisition_rows(soup: BeautifulSoup) -> list[dict]:
    tables = [table for table in soup.find_all("table")
              if "검정연도" in table.get_text(" ", strip=True)
              and "취득자수" in table.get_text(" ", strip=True)]
    # Some pages nest the table in layout tables; use the smallest match.
    if not tables:
        raise ValueError("PQI acquisition table absent")
    table = min(tables, key=lambda item: len(item.get_text(" ", strip=True)))
    rows = []
    for tr in table.find_all("tr"):
        cells = [cell.get_text(" ", strip=True) for cell in tr.find_all(["td", "th"])]
        if len(cells) != 7 or not re.fullmatch(r"20\d\d", cells[0]):
            continue
        rows.append({"year": int(cells[0]), "grade": cells[1],
                     "acquirers": int(cells[5].replace(",", ""))})
    if not rows:
        raise ValueError("PQI has no numeric acquisition rows")
    return rows


def main() -> None:
    db = sqlite3.connect(f"file:{ROOT / 'catalog.sqlite3'}?mode=ro", uri=True)
    entries = []
    for qid, source in SOURCES.items():
        raw = (ROOT / source["path"]).read_bytes()
        actual = hashlib.sha256(raw).hexdigest()
        if actual != source["sha256"]:
            raise ValueError(f"PQI archive changed: {qid}: {actual}")
        soup = BeautifulSoup(raw, "html.parser")
        visible = soup.get_text(" ", strip=True)
        first, second = qid[2:].split("-")
        if not re.search(rf"{first}\s*-\s*{second}", visible):
            raise ValueError(f"PQI registration number mismatch: {qid}")
        identity = db.execute("SELECT name, grade, managing_body, status FROM qualification WHERE id=?",
                              (qid,)).fetchone()
        if identity is None or identity[3] != "등록완료":
            raise ValueError(f"Catalog identity missing/inactive: {qid}")
        rows = acquisition_rows(soup)
        best = max(rows, key=lambda row: row["acquirers"])
        future_events = [
            {"event_id": row[0], "source_id": row[1], "exam_start": row[2]}
            for row in db.execute("SELECT id,source_id,exam_start FROM exam_event "
                                  "WHERE qualification_id=? AND exam_start>=? "
                                  "ORDER BY exam_start,id", (qid, "2026-12-06"))
        ]
        acquisition = db.execute(
            "SELECT lower_bound_count,source_id,verdict,breakdown_json "
            "FROM qualification_acquisition_evidence WHERE qualification_id=?", (qid,)
        ).fetchone()
        visible = db.execute(
            "SELECT 1 FROM qualification q WHERE q.id=? AND "
            + visible_qualification_sql(db, "q"), (qid,)
        ).fetchone() is not None
        entries.append({
            "qualification_id": qid,
            "qualification_name": identity[0],
            "grade": identity[1],
            "issuer": identity[2],
            "pqi_url": source["url"],
            "raw_path": source["path"],
            "raw_sha256": actual,
            "importer": source["importer"],
            "pqi_acquisition_row_count": len(rows),
            "largest_single_grade_year": best,
            "single_grade_year_over_1000": best["acquirers"] > 1000,
            "official_cumulative_distinct_count_in_reviewed_sources": False,
            "acquisition_evidence_in_database": ({
                "lower_bound_count": acquisition[0], "source_id": acquisition[1],
                "verdict": acquisition[2], "breakdown": json.loads(acquisition[3]),
            } if acquisition else None),
            "catalog_visible": visible,
            "future_saved_events": future_events,
            "future_saved_event_count": len(future_events),
            "decision": ("threshold_proven_by_one_grade_year" if best["acquirers"] > 1000
                         else "hold_pending_official_cumulative_distinct_count"),
        })
    result = {
        "checked_at_kst": datetime.now(timezone(timedelta(hours=9))).isoformat(),
        "policy": "A single PQI grade-year count above 1,000 establishes a lower bound. Annual or grade rows are not summed; a separate official cumulative distinct count has not been found for the held registrations.",
        "entries": entries,
        "database_mutated": False,
        "recommendation": "Keep all catalog entries visible. Remove only future exam events for held registrations and correct the three KKF over_1000_verified evidence rows to current_total_unknown; fix importer threshold guards before any reimport. Restore dates only when an exact official cumulative distinct count is verified.",
    }
    OUTPUT.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    for entry in entries:
        print(entry["qualification_id"], entry["largest_single_grade_year"],
              entry["future_saved_event_count"], entry["decision"])
    print(OUTPUT)


if __name__ == "__main__":
    main()
