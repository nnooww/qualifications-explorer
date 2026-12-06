"""Apply the KKF round-120 personal grooming result announcement, opt-in only.

The 2026-12-18 result belongs to the 2026-12-12 *personal* sitting. It must
not be applied to the earlier 2026-12-07 designated-institution sitting or
other KKF exams on 2026-12-12.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sqlite3
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from bs4 import BeautifulSoup


ROOT = Path(__file__).resolve().parent
NOTICE = ROOT / "raw/kkf_round120_groomer_result_notice_extract_20261206_private_high_agent.txt"
PQI = ROOT / "raw/pqi_kkf_groomer_2008_0204_20261206_private_high_agent.html"
AUDIT = ROOT / "audit_kkf_round120_groomer_result_2026_private_high_agent.json"
NOTICE_URL = "https://www.thekkf.or.kr/m/10_etc/01_notice.php?mode=view&page=1&seq=12791"
RETRIEVAL_URL = "https://r.jina.ai/https://www.thekkf.or.kr/m/10_etc/01_notice.php?mode=view&page=1%26seq=12791"
PQI_URL = "https://www.pqi.or.kr/inf/qul/infQulBasDetail.do?qulId=339"
NOTICE_SHA256 = "3057a5e4999c397747b74f22a25fe5af94640981c02275f2b85976f1a42dd274"
PQI_SHA256 = "010dddf32960a28016ca09d190f189013ed0e9dce530f5c102f444cf8fccdc8b"
QID = "P:2008-0204"
EVENT_ID = "kkf-groomer-applications-20261125:a629ce6249bb67b227b3"
EXAM_DATE = "2026-12-12"
RESULT_DATE = "2026-12-18"
APPLICATION_URL = "https://www.thekkf.or.kr/new_home/05_license/test_apply.php?t=1"


def verify_official_sources() -> dict:
    for path, expected in ((NOTICE, NOTICE_SHA256), (PQI, PQI_SHA256)):
        actual = hashlib.sha256(path.read_bytes()).hexdigest()
        if actual != expected:
            raise ValueError(f"Official evidence changed: {path.name}: {actual}")

    notice = NOTICE.read_text(encoding="utf-8")
    if f"URL Source: {NOTICE_URL}" not in notice:
        raise ValueError("KKF extract is not from the reviewed official notice")
    for phrase in (
        "제120회 KKF 전국 애견미용사",
        "자격검정(개인)",
        "합격자 발표는 12월 18일(금) 16시 이후",
        "★ 일자 : 26년 12월 12일(토)",
        "수도권 - 서울호서직업전문학교",
        "경상권 - 고프로애견미용학원",
    ):
        if phrase not in notice:
            raise ValueError(f"KKF notice does not confirm: {phrase}")
    if date.fromisoformat(EXAM_DATE).weekday() != 5 or date.fromisoformat(RESULT_DATE).weekday() != 4:
        raise ValueError("KKF notice weekdays do not match the calendar")

    pqi = BeautifulSoup(PQI.read_bytes(), "html.parser")
    pqi_text = pqi.get_text(" ", strip=True)
    if "2008-0204" not in pqi_text or "사단법인한국애견연맹" not in pqi_text:
        raise ValueError("PQI registration or issuer changed")
    grade3 = [tr.get_text(" ", strip=True) for tr in pqi.find_all("tr")
              if tr.get_text(" ", strip=True).startswith("2025 3급 ")]
    if grade3 != ["2025 3급 195 4,766 4,706 3,879 82.43"]:
        raise ValueError(f"PQI single-grade acquirers changed: {grade3}")
    return {"2025_grade3_acquirers": 3879,
            "exam_date": EXAM_DATE, "result_date": RESULT_DATE,
            "result_time": "16:00 이후", "application_url": APPLICATION_URL}


def apply_result(connection: sqlite3.Connection) -> dict:
    identity = connection.execute(
        "SELECT name,managing_body,status,grade,registration_number "
        "FROM qualification WHERE id=?", (QID,),
    ).fetchone()
    expected_identity = ("애견미용사", "사단법인한국애견연맹", "등록완료",
                         "사범,교사,1급,2급,3급", "2008-0204")
    if identity != expected_identity:
        raise ValueError(f"KKF qualification identity changed: {identity}")
    row = connection.execute(
        "SELECT qualification_id,source_id,exam_title,round_label,exam_start,exam_end,"
        "registration_start,registration_end,result_date,source_record_url "
        "FROM exam_event WHERE id=?", (EVENT_ID,),
    ).fetchone()
    expected_prefix = (QID, "kkf-groomer-applications-20261125",
                       "제120회 KKF 전국 애견미용사 자격검정(개인)", "제120회",
                       EXAM_DATE, EXAM_DATE, "2026-11-02", "2026-11-27")
    if not row or row[:8] != expected_prefix:
        raise ValueError(f"KKF personal sitting identity changed: {row}")
    if row[8] not in (None, RESULT_DATE):
        raise ValueError(f"Existing KKF result date differs: {row[8]}")
    if row[9] not in (APPLICATION_URL, NOTICE_URL):
        raise ValueError(f"KKF record source changed: {row[9]}")
    with connection:
        connection.execute(
            "UPDATE exam_event SET result_date=?,source_record_url=? WHERE id=?",
            (RESULT_DATE, NOTICE_URL, EVENT_ID),
        )
    return {"event_id": EVENT_ID, "previous_result_date": row[8],
            "result_date": RESULT_DATE, "rows_changed": int(row[8] != RESULT_DATE)}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, default=ROOT / "catalog.sqlite3")
    parser.add_argument("--import", dest="do_import", action="store_true")
    parser.add_argument("--audit-output", type=Path, default=AUDIT)
    args = parser.parse_args()
    evidence = verify_official_sources()
    outcome = None
    if args.do_import:
        with sqlite3.connect(args.database, timeout=60) as connection:
            outcome = apply_result(connection)
    audit = {
        "checked_at_kst": datetime.now(ZoneInfo("Asia/Seoul")).isoformat(timespec="seconds"),
        "qualification_id": QID,
        "registration_number": "2008-0204",
        "event_id": EVENT_ID,
        "official_sources": [
            {"url": NOTICE_URL, "retrieval_url": RETRIEVAL_URL,
             "path": NOTICE.relative_to(ROOT).as_posix(), "sha256": NOTICE_SHA256,
             "capture_note": "Issuer notice header only; omitted the examinee table and masked personal identifiers"},
            {"url": PQI_URL, "path": PQI.relative_to(ROOT).as_posix(), "sha256": PQI_SHA256},
            {"url": APPLICATION_URL,
             "note": "Original KKF application list preserves the exact personal-sitting application dates"},
        ],
        "evidence": evidence,
        "scope": "Only the 2026-12-12 round-120 personal sitting; not the 2026-12-07 institution exam or other 2026-12-12 institution exams",
        "imported": args.do_import,
        "outcome": outcome,
    }
    args.audit_output.write_text(json.dumps(audit, ensure_ascii=False, indent=2) + "\n",
                                 encoding="utf-8")
    print(json.dumps({"verified": True, "qualification_id": QID,
                      "exam_date": EXAM_DATE, "result_date": RESULT_DATE,
                      "imported": args.do_import}, ensure_ascii=False))


if __name__ == "__main__":
    main()
