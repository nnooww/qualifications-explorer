"""Pin current Kuksiwon schedule pages for two qualifications without future dates.

The 2026-11-28 exams are historical as of 2026-12-01. A page that later
announces a new exam must be reviewed separately instead of silently keeping
the "no published date" note.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import requests
from bs4 import BeautifulSoup

from collect_kuksiwon_2027 import schedule_row


ROOT = Path(__file__).resolve().parent
NOTES = ROOT / "non_qnet_schedule_sources.json"
AUDIT = ROOT / "audit_kuksiwon_two_unannounced_20261201.json"
RAW = ROOT / "raw"
TARGETS = {
    "NP:응급구조사": (
        "응급구조사",
        "https://www.kuksiwon.or.kr/subcnt/c_2022/1/view.do?seq=7&itm_seq=17",
        "kuksiwon_emergency_20261201.html",
    ),
    "NP:치과기공사": (
        "치과기공사",
        "https://www.kuksiwon.or.kr/subcnt/c_2016/1/view.do?seq=7&itm_seq=10",
        "kuksiwon_dental_technician_20261201.html",
    ),
}


def collect() -> list[dict]:
    records = []
    for identifier, (name, url, filename) in TARGETS.items():
        response = requests.get(url, timeout=30)
        response.raise_for_status()
        html = response.content
        soup = BeautifulSoup(html, "html.parser")
        exam_row = schedule_row(soup, "시험시행")
        if "2026. 11. 28" not in exam_row or "2027." in exam_row:
            raise ValueError(f"Unexpected exam schedule for {name}: {exam_row}")
        if f"{name} 시험일정" not in soup.get_text(" ", strip=True):
            raise ValueError(f"Wrong profession page for {name}")
        path = RAW / filename
        path.write_bytes(html)
        records.append({
            "id": identifier,
            "name": name,
            "url": url,
            "raw_path": str(path.relative_to(ROOT)).replace("\\", "/"),
            "sha256": hashlib.sha256(html).hexdigest(),
            "displayed_exam_row": exam_row,
            "future_exam_day_on_current_page": False,
        })
    return records


def main() -> None:
    records = collect()
    with sqlite3.connect(f"file:{ROOT / 'catalog.sqlite3'}?mode=ro", uri=True) as connection:
        for row in records:
            actual = connection.execute(
                "SELECT name, managing_body FROM qualification WHERE id=? AND family='national_professional'",
                (row["id"],),
            ).fetchone()
            if actual != (row["name"], "한국보건의료인국가시험원"):
                raise ValueError(f"Catalog identity/issuer mismatch: {row['id']}: {actual}")
    notes = json.loads(NOTES.read_text(encoding="utf-8"))
    for row in records:
        notes["by_qualification"][row["id"]] = {
            "url": row["url"],
            "label": f"국시원 {row['name']} 직종별 시험일정",
            "kind": "issuer_schedule_page",
            "note": (
                "국시원 직종별 일정 페이지에 표시된 최근 시험은 2026년 11월 28일에 끝났습니다. "
                "이 페이지에서 다음 시험의 정확한 날짜는 아직 발표되지 않았습니다."
            ),
            "status_label": "일정 공개 없음",
        }
    NOTES.write_text(json.dumps(notes, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    audit = {
        "checked_at_kst": datetime.now(ZoneInfo("Asia/Seoul")).isoformat(timespec="seconds"),
        "scope": "Kuksiwon profession schedule pages for two national professional qualifications",
        "records": records,
        "source_note_file": NOTES.name,
        "new_future_events": 0,
    }
    AUDIT.write_text(json.dumps(audit, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"source_notes": len(records), "future_events": 0, "audit": AUDIT.name}, ensure_ascii=False))


if __name__ == "__main__":
    main()
