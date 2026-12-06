"""Audit two saved private exams whose distinct-acquirer gate is unresolved.

The audit saves exact PQI detail-page bytes and reads the catalog without
modifying it. A PQI annual-row sum is never used as a distinct-person count.
"""

from __future__ import annotations

import hashlib
import json
import re
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

import requests
from bs4 import BeautifulSoup


ROOT = Path(__file__).resolve().parent
RAW = ROOT / "raw" / "gtq_ai_origin_practitioner_threshold_20261206_agent"
OUTPUT = ROOT / "audit_gtq_ai_origin_practitioner_threshold_20261206_agent.json"
KST = timezone(timedelta(hours=9))
TARGETS = {
    "P:2025-007004": ("133587", "GTQ-AI(그래픽기술자격-AI)", "한국생산성본부"),
    "P:2015-004250": ("28361", "원산지실무사", "한국원산지정보원"),
}


def annual_rows(soup: BeautifulSoup) -> list[dict]:
    table = soup.find("table", id="grdStatTb")
    if table is None:
        return []
    output = []
    for tr in table.find_all("tr"):
        cells = [cell.get_text(" ", strip=True) for cell in tr.find_all(["td", "th"])]
        if len(cells) >= 6 and re.fullmatch(r"20\d\d", cells[0]) and cells[5].replace(",", "").isdigit():
            output.append({"year": int(cells[0]), "grade": cells[1],
                           "acquirers": int(cells[5].replace(",", ""))})
    return output


def main() -> None:
    RAW.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(f"file:{ROOT / 'catalog.sqlite3'}?mode=ro", uri=True)
    session = requests.Session()
    entries = []
    for qid, (pqi_id, name, issuer) in TARGETS.items():
        url = f"https://www.pqi.or.kr/inf/qul/infQulBasDetail.do?qulId={pqi_id}"
        response = session.get(url, timeout=30)
        response.raise_for_status()
        raw = response.content
        soup = BeautifulSoup(raw, "html.parser")
        visible = soup.get_text(" ", strip=True)
        first, second = qid[2:].split("-")
        if (not re.search(rf"{first}\s*-\s*{second}", visible)
                or name.replace(" ", "") not in visible.replace(" ", "")
                or issuer not in visible):
            raise ValueError(f"PQI registration/name/issuer mismatch: {qid}")
        identity = connection.execute(
            "SELECT name,managing_body,status,registration_number FROM qualification WHERE id=?",
            (qid,),
        ).fetchone()
        if identity != (name, issuer, "등록완료", qid[2:]):
            raise ValueError(f"Catalog identity changed: {qid}: {identity}")
        path = RAW / f"pqi_{qid[2:]}.html"
        path.write_bytes(raw)
        rows = annual_rows(soup)
        largest = max(rows, key=lambda row: row["acquirers"], default=None)
        events = [
            {"id": row[0], "source_id": row[1], "exam_start": row[2]}
            for row in connection.execute(
                "SELECT id,source_id,exam_start FROM exam_event "
                "WHERE qualification_id=? AND exam_start>=? ORDER BY exam_start,id",
                (qid, "2026-12-06"),
            )
        ]
        entries.append({
            "qualification_id": qid,
            "name": name,
            "issuer": issuer,
            "pqi_url": url,
            "pqi_raw_path": str(path.relative_to(ROOT)).replace("\\", "/"),
            "pqi_raw_sha256": hashlib.sha256(raw).hexdigest(),
            "annual_acquisition_rows": rows,
            "largest_single_grade_year": largest,
            "one_grade_year_over_1000": bool(largest and largest["acquirers"] > 1000),
            "official_cumulative_distinct_count_in_reviewed_source": False,
            "saved_future_events": events,
            "saved_future_event_count": len(events),
            "decision": "hold_candidate_pending_official_distinct_holder_evidence",
        })
    result = {
        "checked_at_kst": datetime.now(KST).isoformat(timespec="seconds"),
        "policy": "Official cumulative DISTINCT acquirers >1,000 or a single grade-year PQI count >1,000; annual sums do not prove distinct holders.",
        "entries": entries,
        "database_mutated": False,
        "caveat": "The absence of a published count does not prove 1,000 or fewer current holders. These are review candidates, not verified low-acquisition qualifications.",
    }
    OUTPUT.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    for entry in entries:
        print(entry["qualification_id"], entry["largest_single_grade_year"],
              entry["saved_future_event_count"], entry["decision"])
    print(OUTPUT)


if __name__ == "__main__":
    main()
