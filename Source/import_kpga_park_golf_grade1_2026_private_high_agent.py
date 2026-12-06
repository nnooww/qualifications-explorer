"""Validate one regional 2026 park-golf instructor examination from issuer sources.

The issuer PDF covers Daejeon, Ulsan, Sejong and university applicants only.
The PDF's same-day check-in time is not an application period. No 2027 exam or
result date is inferred. Import is opt-in, so research never edits the shared DB.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sqlite3
from datetime import datetime
from pathlib import Path
from urllib.parse import urljoin
from zoneinfo import ZoneInfo

import fitz
from bs4 import BeautifulSoup

from build_exam_events import INSERT_EVENT, empty_event, upsert_source


ROOT = Path(__file__).resolve().parent
NOTICE = ROOT / "raw/kpga_2026_grade1_announcement_20261206_private_high_agent.html"
PLAN = ROOT / "raw/kpga_2026_grade1_schedule_20261206_private_high_agent.pdf"
PQI = ROOT / "raw/pqi_park_golf_2018_004718_20261206_private_high_agent.html"
AUDIT = ROOT / "audit_kpga_park_golf_grade1_2026_private_high_agent.json"
NOTICE_URL = "https://www.kpga7330.com/news-library/announcements/2bf1751a-ca34-402a-9c97-030d154067af"
PQI_URL = "https://www.pqi.or.kr/inf/qul/infQulBasDetail.do?qulId=57748"
SHA256 = {
    NOTICE: "8351e4318591f3ce4b206c6243174908ea4b030f175d3deb0065097063528b72",
    PLAN: "aeeeef6852d03dd167513f2a8f9599b7c81b91ab14abf3ca90a94256df8fb8f0",
    PQI: "f9161067ad5ec704f1ea920230030c2002ffae250f27cddf3c47f672d746d1a0",
}
QID = "P:2018-004718"
SOURCE_ID = "kpga-park-golf-grade1-2026-region-agent"
EVENT_ID = SOURCE_ID + ":sejong-20260828"
EXAM_DATE = "2026-08-28"
REGIONS = "대전, 울산, 세종, 대학부"


def verify_official_sources() -> dict:
    for path, expected in SHA256.items():
        actual = hashlib.sha256(path.read_bytes()).hexdigest()
        if actual != expected:
            raise ValueError(f"Official snapshot changed: {path.name}: {actual}")

    notice_soup = BeautifulSoup(NOTICE.read_bytes(), "html.parser")
    notice = notice_soup.get_text(" ", strip=True)
    if "2026년도 1급 지도자 자격검정 세부계획 및 조편성 알림" not in notice:
        raise ValueError("Issuer notice title changed")
    if "2026 1급지도자 자격검정 세부계획 및 일정표.pdf" not in notice:
        raise ValueError("Issuer notice PDF link changed")
    attachment = notice_soup.find("a", attrs={"download": "2026 1급지도자 자격검정 세부계획 및 일정표.pdf"})
    if not attachment or not attachment.get("href"):
        raise ValueError("Issuer notice lacks official plan download link")
    pdf_url = urljoin(NOTICE_URL, attachment["href"])
    if not pdf_url.startswith("https://www.kpga7330.com/api/download?"):
        raise ValueError("Issuer PDF download moved off the verified host")

    with fitz.open(PLAN) as pdf:
        if len(pdf) != 4:
            raise ValueError("Issuer plan page count changed")
        page = pdf[0].get_text()
        for phrase in (
            "1급지도자 자격검정 세부계획",
            "응 시 일: 2026. 8. 28. (금)",
            "해당시도: 대전, 울산, 세종, 대학부",
            "필기장소: 대평동복합커뮤니티센터",
            "실기장소: 세종특별자치시 금강파크골프장",
        ):
            if phrase not in page:
                raise ValueError(f"Issuer plan no longer confirms {phrase}")

    soup = BeautifulSoup(PQI.read_bytes(), "html.parser")
    text = soup.get_text(" ", strip=True)
    if "2018-004718" not in text or "사단법인 대한파크골프협회" not in text:
        raise ValueError("PQI registration or issuer changed")
    grade_rows = [tr.get_text(" ", strip=True) for tr in soup.find_all("tr")
                  if tr.get_text(" ", strip=True).startswith("2025 2급 ")]
    if grade_rows != ["2025 2급 17 9,448 9,222 7,687 83.36"]:
        raise ValueError("PQI 2025 grade-2 acquisition evidence changed")
    return {"exam_date": EXAM_DATE, "grade": "1급", "regions": REGIONS,
            "official_pdf_url": pdf_url,
            "2025_grade2_acquirers": 7687}


def build_event(source: dict) -> dict:
    event = empty_event(EVENT_ID, SOURCE_ID, 1, "파크골프지도자", source)
    event.update(
        source_record_id="2026-grade1-sejong-daejeon-ulsan-university",
        source_record_url=NOTICE_URL,
        qualification_id=QID,
        qualification_type="등록 민간자격",
        exam_title="2026년 파크골프지도자 1급 지역별 자격검정 (대전, 울산, 세종, 대학부 대상)",
        exam_kind="1급 지도자 지역별 자격검정",
        round_label="2026년 1급 (대전, 울산, 세종, 대학부 대상)",
        phase="unspecified",
        phase_raw="필기 및 실기",
        schedule_year="2026",
        schedule_year_basis="official_issuer_notice",
        exam_date_raw="2026. 8. 28. (금)",
        exam_start=EXAM_DATE,
        exam_end=EXAM_DATE,
        exam_location="필기: 세종 대평동복합커뮤니티센터, 실기: 세종 금강파크골프장",
        registration_start=None,
        registration_end=None,
        result_date=None,
    )
    return event


def import_event(connection: sqlite3.Connection, event: dict) -> dict:
    identity = connection.execute(
        "SELECT name,managing_body,status,grade,registration_number "
        "FROM qualification WHERE id=?", (QID,),
    ).fetchone()
    if identity != ("파크골프지도자", "사단법인 대한파크골프협회", "등록완료",
                    "2급,1급", "2018-004718"):
        raise ValueError(f"Park-golf qualification identity changed: {identity}")
    duplicate = connection.execute(
        "SELECT id FROM exam_event WHERE qualification_id=? AND exam_start=? "
        "AND source_id<>? LIMIT 1", (QID, EXAM_DATE, SOURCE_ID),
    ).fetchone()
    if duplicate:
        raise ValueError(f"Another source already records this regional examination: {duplicate[0]}")
    before = connection.execute("SELECT COUNT(*) FROM exam_event").fetchone()[0]
    replaced = connection.execute(
        "SELECT COUNT(*) FROM exam_event WHERE source_id=?", (SOURCE_ID,),
    ).fetchone()[0]
    connection.execute("PRAGMA foreign_keys=ON")
    with connection:
        upsert_source(connection, {
            "id": SOURCE_ID,
            "title": "2026년도 1급 지도자 자격검정 세부계획 및 조편성 알림",
            "provider": "사단법인 대한파크골프협회",
            "source_url": NOTICE_URL,
            "raw_path": PLAN.relative_to(ROOT).as_posix(),
            "retrieved_at_kst": datetime.now(ZoneInfo("Asia/Seoul")).isoformat(timespec="seconds"),
            "source_modified_at": "2026-08-12",
            "sha256": SHA256[PLAN],
            "rows": 1,
        })
        connection.execute("DELETE FROM exam_event WHERE source_id=?", (SOURCE_ID,))
        connection.execute(INSERT_EVENT, event)
        if connection.execute("PRAGMA foreign_key_check").fetchall():
            raise ValueError("Park-golf import violates foreign keys")
        after = connection.execute("SELECT COUNT(*) FROM exam_event").fetchone()[0]
        if after != before - replaced + 1:
            raise ValueError("Unexpected event count change")
    return {"before": before, "after": after, "replaced": replaced}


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
            outcome = import_event(connection, build_event(evidence))
    audit = {
        "checked_at_kst": datetime.now(ZoneInfo("Asia/Seoul")).isoformat(timespec="seconds"),
        "qualification_id": QID,
        "registration_number": "2018-004718",
        "official_sources": [
            {"url": NOTICE_URL, "path": NOTICE.relative_to(ROOT).as_posix(), "sha256": SHA256[NOTICE]},
            {"url": evidence["official_pdf_url"], "path": PLAN.relative_to(ROOT).as_posix(), "sha256": SHA256[PLAN]},
            {"url": PQI_URL, "path": PQI.relative_to(ROOT).as_posix(), "sha256": SHA256[PQI]},
        ],
        "evidence": evidence,
        "scope": "2026-08-28 regional 1급 sitting for Daejeon, Ulsan, Sejong and university applicants; not a nationwide exam date",
        "registration_period": None,
        "registration_caveat": "The PDF lists same-day check-in times, not an application period",
        "result_date": None,
        "future_2027_date_inferred": False,
        "issuer_host": "www.kpga7330.com",
        "imported": args.do_import,
        "outcome": outcome,
    }
    args.audit_output.write_text(json.dumps(audit, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"verified": True, "qualification_id": QID,
                      "exam_date": EXAM_DATE, "imported": args.do_import}, ensure_ascii=False))


if __name__ == "__main__":
    main()
