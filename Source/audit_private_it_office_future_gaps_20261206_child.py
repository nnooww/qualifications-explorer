"""Read-only audit of remaining private IT/office schedule fields.

Course enrolment is deliberately not mapped to examination registration.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

import requests
from bs4 import BeautifulSoup


ROOT = Path(__file__).resolve().parent
RAW_DIR = ROOT / "raw" / "private_it_office_gap_20261206_child"
AUDIT = ROOT / "audit_private_it_office_future_gaps_20261206_child.json"
KMA_URL = (
    "https://www.kma.or.kr/usrs/eduRegMgnt/eduRegInfoDetailForm.do?"
    "CRSCD=&CRSSEQ_ID=129415&mkey=36333&p_crscd=&p_crsseq_id=129415&"
    "p_ctgry_id=565&p_edutype_cd=002&p_hmpgcd=30&p_view_type=S"
)
CSK_URL = "https://csk.or.kr/usraccept1.do"
KDIMA_URL = "https://kdima.or.kr/notice"
KBI_URL = "https://www.kbi.or.kr/platformWeb/Qual.do?cmd=openPage&pageName=qualTestScheduleList"
TOPAS_URL = "https://www.topasweb.com/user/subj/SubjSeqUserList.do?searchEduCategoryCd=DAAA03"


def snapshot(name: str, url: str, required: tuple[str, ...]) -> dict:
    response = requests.get(url, timeout=25)
    response.raise_for_status()
    content = response.content
    response.encoding = response.apparent_encoding
    text = BeautifulSoup(response.text, "html.parser").get_text(" ", strip=True)
    missing = [needle for needle in required if needle not in text]
    if missing:
        raise ValueError(f"{name} changed; expected text missing: {missing}")
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    raw_path = RAW_DIR / f"{name}.html"
    raw_path.write_bytes(content)
    return {
        "url": url,
        "raw_path": raw_path.relative_to(ROOT).as_posix(),
        "sha256": hashlib.sha256(content).hexdigest(),
        "required_text": list(required),
    }


def existing_snapshot(path: Path, url: str, required: tuple[str, ...]) -> dict:
    content = path.read_bytes()
    text = BeautifulSoup(content.decode("utf-8"), "html.parser").get_text(" ", strip=True)
    missing = [needle for needle in required if needle not in text]
    if missing:
        raise ValueError(f"Existing source changed; expected text missing: {missing}")
    return {
        "url": url,
        "raw_path": path.relative_to(ROOT).as_posix(),
        "sha256": hashlib.sha256(content).hexdigest(),
        "required_text": list(required),
        "snapshot_origin": "Previously saved official HTML; live page also checked in browser on 2026-12-06",
    }


def event(connection: sqlite3.Connection, identifier: str) -> dict:
    connection.row_factory = sqlite3.Row
    row = connection.execute(
        "SELECT id,qualification_id,exam_title,registration_start,registration_end,"
        "exam_start,result_date,source_record_url FROM exam_event WHERE id=?",
        (identifier,),
    ).fetchone()
    if row is None:
        raise ValueError(f"Missing expected event: {identifier}")
    return dict(row)


def main() -> None:
    sources = {
        "kma": existing_snapshot(
            ROOT / "raw" / "kma_climate_2026_dec_20261125.html",
            KMA_URL,
            ("기후공시 전문가 자격 과정", "2026-12-10 ~ 2026-12-11",
             "2026-11-06 ~ 2026-12-09", "기후공시전문가 자격시험", "2025-007288"),
        ),
        "csk": snapshot(
            "csk_cpt_registration",
            CSK_URL,
            ("2612", "창의프로그래밍능력평가", "2026년 12월 18일", "2026년 12월 22일"),
        ),
        "kdima": snapshot(
            "kdima_notice_list", KDIMA_URL,
            ("2027년 치과보험청구사 연간 시험 일정안내",
             "12월 20일 시행 치과보험청구사 3급, 2급 필기, 1급 접수기간 안내"),
        ),
    }
    kbi_raw = ROOT / "raw" / "kbi_exam_calendar_2027_20261201.json"
    kbi = json.loads(kbi_raw.read_text(encoding="utf-8"))
    kbi_cpb_second = [r for r in kbi["ds"] if r["I_QLFN"] == "25" and r["Q_NUM"] == "12"]
    if len(kbi_cpb_second) != 1 or kbi_cpb_second[0]["D_INT_ACPT_DT"] != "~":
        raise ValueError("KBI 2027 CPB second-stage source changed")
    topas_raw = ROOT / "raw" / "topas_online_test_20261206.html"
    with sqlite3.connect(f"file:{ROOT / 'catalog.sqlite3'}?mode=ro", uri=True) as db:
        records = {
            "kma_course_exam": event(db, "kma-climate-disclosure-2026-dec:2026-12-11"),
            "kbi_cpb_second": event(db, "kbi-2027-official-calendar:25:12:2027-10-23"),
            "csk_cpt_18": event(db, "csk-cpt-2026-december-registration:2026-12-18"),
            "csk_cpt_22": event(db, "csk-cpt-2026-december-registration:2026-12-22"),
            "kdima_practical": event(db, "kdima-dental-2026-winter:2027-01-17:2급:practical"),
        }
        topas_count = db.execute(
            "SELECT COUNT(*) FROM exam_event WHERE source_id='topas-online-test-live-20261206' "
            "AND exam_start>='2026-12-06' AND result_date IS NULL"
        ).fetchone()[0]
    if records["kma_course_exam"]["registration_start"] is not None:
        raise ValueError("KMA registration already populated")
    if records["kbi_cpb_second"]["registration_start"] is not None:
        raise ValueError("KBI second-stage registration already populated")
    if topas_count != 35:
        raise ValueError(f"TOPAS source count changed: {topas_count}")
    audit = {
        "checked_at_kst": datetime.now(timezone(timedelta(hours=9))).isoformat(timespec="seconds"),
        "scope": "Already saved private IT/office future exam events with open registration or result fields",
        "new_exact_exam_registration_or_result_fields": 0,
        "sources": sources,
        "existing_sources": {
            "kbi": {"url": KBI_URL, "raw_path": kbi_raw.relative_to(ROOT).as_posix(),
                    "sha256": hashlib.sha256(kbi_raw.read_bytes()).hexdigest()},
            "topas": {"url": TOPAS_URL, "raw_path": topas_raw.relative_to(ROOT).as_posix(),
                      "sha256": hashlib.sha256(topas_raw.read_bytes()).hexdigest()},
        },
        "findings": {
            "kma_course_exam": {
                "event": records["kma_course_exam"],
                "course_application_start": "2026-11-06",
                "course_application_end": "2026-12-09",
                "decision": "Leave exam registration blank: official date labels are course application, not exam application.",
            },
            "kbi_cpb_second": {
                "event": records["kbi_cpb_second"],
                "official_registration_raw": kbi_cpb_second[0]["D_INT_ACPT_DT"],
                "decision": "Leave registration blank: issuer 2027 calendar has no period for second-stage training.",
            },
            "csk_cpt": {
                "events": [records["csk_cpt_18"], records["csk_cpt_22"]],
                "decision": "Registration and exam are saved; issuer registration page has no exact result announcement day.",
            },
            "topas": {
                "future_events_missing_result": topas_count,
                "decision": "Live test listing has registration and exam fields, but no result day; other official result channel not verified.",
            },
            "kdima_practical": {
                "event": records["kdima_practical"],
                "decision": "2027-01-17 practical application/result dates not found in current notice-list snapshot; do not derive from earlier rounds.",
            },
        },
        "already_audited_without_published_exact_result_day": [
            "AICE 2027 (28 events)", "KSTQB 2026–2027 (15 events)",
            "치과보험청구사 2026-12-20 written (3 events)",
            "앱창의개발능력 ADT 2026-12-19 expert (1 event)",
        ],
        "shared_database_modified": False,
    }
    AUDIT.write_text(json.dumps(audit, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"new_exact_fields": 0, "topas_missing_result": topas_count,
                      "audit": AUDIT.name}, ensure_ascii=False))


if __name__ == "__main__":
    main()
