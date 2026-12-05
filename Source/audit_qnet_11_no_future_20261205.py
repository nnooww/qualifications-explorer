"""Archive and compare Q-Net's current item calendars for 11 undated items.

Read-only for catalog.sqlite3; writes only this audit and raw HTML snapshots.
"""

from __future__ import annotations

import hashlib
import json
import re
import sqlite3
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import requests
from bs4 import BeautifulSoup


ROOT = Path(__file__).resolve().parent
DB = ROOT / "catalog.sqlite3"
RAW_DIR = ROOT / "raw" / "qnet_11_no_future_20261205"
AUDIT = ROOT / "audit_qnet_11_no_future_20261205.json"
PROFESSIONAL_PREANNOUNCEMENT = ROOT / "raw" / "qnet_professional_2027_preplan_20261128.html"
PROFESSIONAL_PREANNOUNCEMENT_SHA256 = "4207667e3ad417cf88cf157015c709a260beb0bcd0e6f8d0883287ddf69e60af"
PROFESSIONAL_PREANNOUNCEMENT_URL = "https://www.q-net.or.kr/man004.do?ARTL_SEQ=5282729&BOARD_ID=Q001&gSite=L&id=man00402"
ITEMS = (
    ("NP:소방안전교육사", "9657"),
    ("NT:기사:프레스금형기사", "1025"),
    ("NT:산업기사:광학기기산업기사", "2108"),
    ("NT:산업기사:궤도장비정비산업기사", "2051"),
    ("NT:산업기사:제품디자인산업기사", "2432"),
    ("NT:산업기사:포장산업기사", "2431"),
    ("NT:기능사:궤도장비정비기능사", "6051"),
    ("NT:기능사:석공예기능사", "6792"),
    ("NT:기능사:신발제조기능사", "7904"),
    ("NT:기능사:제품응용모델링기능사", "6793"),
    ("QN:T:9537", "9537"),
)


def official_url(code: str) -> str:
    return (
        "https://www.q-net.or.kr/crf005.do?gId=&gSite=Q&id=crf00503s02"
        f"&jmCd={code}&jmInfoDivCcd=B0"
    )


def calendar_text(html: bytes) -> str | None:
    soup = BeautifulSoup(html, "html.parser")
    for table in soup.find_all("table"):
        value = table.get_text(" ", strip=True)
        if "원서접수" in value and "시험" in value and re.search(r"20\d{2}년", value):
            return " ".join(value.split())
    return None


def professional_non_operation_evidence() -> dict:
    raw = PROFESSIONAL_PREANNOUNCEMENT.read_bytes()
    if hashlib.sha256(raw).hexdigest() != PROFESSIONAL_PREANNOUNCEMENT_SHA256:
        raise ValueError("Official 2027 professional preannouncement archive changed")
    text = " ".join(BeautifulSoup(raw, "html.parser").get_text(" ", strip=True).split())
    statement = "소방안전교육사, 호텔경영사는 격년 시행 자격으로 2027년 미시행"
    if statement not in text:
        raise ValueError("Official 2027 non-operation statement is absent")
    return {
        "year_2027_status": "official_preannouncement_not_operated",
        "professional_preannouncement_url": PROFESSIONAL_PREANNOUNCEMENT_URL,
        "professional_preannouncement_raw_path": PROFESSIONAL_PREANNOUNCEMENT.relative_to(ROOT).as_posix(),
        "professional_preannouncement_sha256": PROFESSIONAL_PREANNOUNCEMENT_SHA256,
        "professional_preannouncement_statement": statement,
    }


def main() -> None:
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    non_operation = professional_non_operation_evidence()
    connection = sqlite3.connect(DB)
    entries = []
    for qid, code in ITEMS:
        row = connection.execute(
            "SELECT name, status FROM qualification WHERE id=?", (qid,)
        ).fetchone()
        if row is None:
            raise ValueError(f"Missing qualification: {qid}")
        url = official_url(code)
        entry = {"qualification_id": qid, "name": row[0], "qnet_code": code,
                 "official_url": url}
        try:
            response = requests.get(url, timeout=20)
            response.raise_for_status()
            text = calendar_text(response.content)
            if not text:
                entry["state"] = "calendar_not_extracted"
                entry["http_status"] = response.status_code
                entry["year_2027_status"] = "undetermined_page_not_extracted"
            else:
                raw_path = RAW_DIR / f"{code}.html"
                raw_path.write_bytes(response.content)
                entry.update(
                    state="calendar_extracted",
                    raw_path=raw_path.relative_to(ROOT).as_posix(),
                    sha256=hashlib.sha256(response.content).hexdigest(),
                    schedule_text=text,
                    schedule_years=sorted(set(re.findall(r"20\d{2}년", text))),
                    year_2027_status=("published_in_item_calendar" if "2027년" in text
                                      else "not_published_on_checked_item_calendar"),
                )
        except requests.RequestException as exc:
            entry.update(state="request_failed", error_type=type(exc).__name__)
            entry["year_2027_status"] = "undetermined_request_failed"
        if qid == "NP:소방안전교육사":
            entry.update(non_operation)
        entry["checked_at_kst"] = datetime.now(ZoneInfo("Asia/Seoul")).isoformat(timespec="seconds")
        entry["stored_events"] = [
            dict(zip(("id", "phase", "exam_start", "exam_end", "result_date"), values))
            for values in connection.execute(
                "SELECT id, phase, exam_start, exam_end, result_date "
                "FROM exam_event WHERE qualification_id=? ORDER BY exam_start", (qid,)
            )
        ]
        entries.append(entry)
    connection.close()
    payload = {
        "checked_at_kst": datetime.now(ZoneInfo("Asia/Seoul")).isoformat(timespec="seconds"),
        "scope": "11 Q-Net-mapped qualifications without a saved future exam day or preliminary window in schedule_coverage_audit.json",
        "meaning": "An official item calendar is the source for a subject's displayed round, but a multi-day practical window is not an individual appointment day. A missing 2027 row is only a checked current state, not proof the subject is retired. A complete newer Q-Net live API result with an exact date takes precedence over this snapshot.",
        "items": entries,
        "confirmed_2026_window_correction": {
            "qualification_id": "NT:기능사:궤도장비정비기능사",
            "qnet_code": "6051",
            "event_id": "qnet-legacy-2026:6051:1:practical_or_oral",
            "round": "2026년 정기 기능사 4회",
            "first_inspected_stored_exam_end": "2026-12-02",
            "official_practical_window_start": "2026-11-14",
            "official_practical_window_end": "2026-12-05",
            "official_result_date": "2026-12-11",
            "date_role_warning": "The 2026-12-05 date ends an advertised multi-day practical window; it is not a single nationwide appointment day.",
            "prepared_importer": "import_qnet_6051_2026_window_correction.py",
        },
        "database_written": False,
    }
    AUDIT.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"item_count": len(entries), "extracted": sum(e["state"] == "calendar_extracted" for e in entries), "schedule_years": {e["qnet_code"]: e.get("schedule_years") for e in entries}}, ensure_ascii=False))


if __name__ == "__main__":
    main()
