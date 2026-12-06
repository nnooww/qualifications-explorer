"""Compare TOPAS's live official online-test list with upcoming saved events."""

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
URL = "https://www.topasweb.com/user/subj/SubjSeqUserList.do?searchEduCategoryCd=DAAA03"
RAW = ROOT / "raw" / "topas_online_test_20261206.html"
AUDIT = ROOT / "audit_topas_live_recheck_20261206.json"
COURSE_ID = re.compile(r"fnCmdView\(this, '([A-Z0-9]+)'\)")
DATE = re.compile(r"^(\d\d)/(\d\d)/(\d\d)$")
PERIOD = re.compile(r"^(\d\d/\d\d/\d\d)\s*~\s*(\d\d/\d\d/\d\d)$")


def iso(short: str) -> str:
    match = DATE.fullmatch(short)
    if not match:
        raise ValueError(f"Bad date: {short!r}")
    value = f"20{match[1]}-{match[2]}-{match[3]}"
    datetime.strptime(value, "%Y-%m-%d")
    return value


def parse_page(raw: bytes) -> tuple[dict, list]:
    soup = BeautifulSoup(raw, "html.parser")
    if "Online Test 신청" not in soup.get_text(" ", strip=True):
        raise ValueError("Not the TOPAS Online Test application list")
    current = {}
    malformed = []
    for row_number, tr in enumerate(soup.find_all("tr"), 1):
        cells = tr.find_all("td", recursive=False)
        if len(cells) != 5:
            continue
        qualification = cells[2].get_text(" ", strip=True)
        if qualification not in {"항공예약 2급", "항공발권 2급"}:
            continue
        button = cells[1].find("button")
        match = COURSE_ID.fullmatch(button.get("onclick", "")) if button else None
        period = PERIOD.fullmatch(cells[3].get_text(" ", strip=True))
        if not match or not period:
            malformed.append({"row": row_number, "qualification": qualification})
            continue
        course_id = match[1]
        if course_id in current:
            raise ValueError(f"Duplicate course id: {course_id}")
        detail = soup.find("tr", id=f"trDesc{course_id}")
        detail_text = detail.get_text(" ", strip=True) if detail else ""
        application = re.search(r"신청 기간\s*(\d\d/\d\d/\d\d)\s*~\s*(\d\d/\d\d/\d\d)", detail_text)
        current[course_id] = {
            "qualification": qualification,
            "title": button.get_text(" ", strip=True),
            "exam_start": iso(period[1]),
            "exam_end": iso(period[2]),
            "registration_start": iso(application[1]) if application else None,
            "registration_end": iso(application[2]) if application else None,
            "source_row": row_number,
        }
    return current, malformed


def main() -> None:
    response = requests.get(URL, timeout=20, headers={
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "ko-KR,ko;q=0.9,en-US;q=0.8",
    })
    response.raise_for_status()
    raw = response.content
    current, malformed = parse_page(raw)
    today = datetime.now(timezone(timedelta(hours=9))).date().isoformat()
    with sqlite3.connect(ROOT / "catalog.sqlite3") as connection:
        connection.row_factory = sqlite3.Row
        saved = {
            row["source_record_id"]: dict(row)
            for row in connection.execute(
                "SELECT source_record_id,qualification_id,exam_start,exam_end,"
                "registration_start,registration_end FROM exam_event "
                "WHERE qualification_id IN ('P:2017-001265','P:2017-001266') "
                "AND exam_start>=? AND source_record_id IS NOT NULL", (today,),
            )
        }
    future = {key: row for key, row in current.items() if row["exam_start"] >= today}
    added = {key: value for key, value in future.items() if key not in saved}
    removed = {key: value for key, value in saved.items() if key not in future}
    changed = {}
    for key in future.keys() & saved.keys():
        fields = {
            field: {"saved": saved[key][field], "current": future[key][field]}
            for field in ("exam_start", "exam_end", "registration_start", "registration_end")
            if saved[key][field] != future[key][field]
        }
        if fields:
            changed[key] = fields
    RAW.write_bytes(raw)
    report = {
        "checked_at_kst": datetime.now(timezone(timedelta(hours=9))).isoformat(timespec="seconds"),
        "official_url": URL,
        "raw_path": str(RAW.relative_to(ROOT)).replace("\\", "/"),
        "sha256": hashlib.sha256(raw).hexdigest(),
        "today": today,
        "live_future_count": len(future),
        "saved_future_count": len(saved),
        "added": added,
        "removed": removed,
        "changed": changed,
        "malformed": malformed,
    }
    AUDIT.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
