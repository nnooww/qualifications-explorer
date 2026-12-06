"""Verify and optionally import the 2027 임상심리전문가 written/interview exams.

The issuer's official cumulative holder count is 2,081. The operating
society's 2027 calendar publishes exact examination dates but no application
or result dates. This importer deliberately leaves those fields empty.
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

from build_exam_events import INSERT_EVENT, empty_event, upsert_source


ROOT = Path(__file__).resolve().parent
RAW = ROOT / "raw/kcp_clinical_2027_private_high_agent"
PQI = RAW / "pqi.html"
LICENSE = RAW / "koreanpsych_license.html"
SCHEDULE = RAW / "kcp_2027_schedule.html"
AUDIT = ROOT / "audit_kcp_clinical_psychologist_2027_private_high_agent.json"
PQI_URL = "https://www.pqi.or.kr/inf/qul/infQulBasDetail.do?qulId=10144"
LICENSE_URL = "https://www.koreanpsychology.or.kr/psychology/license.html"
SCHEDULE_URL = "https://www.kcp.or.kr/new/page/sub02_3.asp"
QID = "P:2013-1527"
ISSUER = "(사)한국심리학회"
SOURCE_ID = "kcp-clinical-psychologist-2027-private-high-agent"
ACQUISITION_SOURCE_ID = "koreanpsych-clinical-psychologist-cumulative-2023-private-high-agent"
HASHES = {
    PQI: "69e3871a808e651d6b298a36291a89f1e217959baa1da7d7e3fe5df801076096",
    LICENSE: "f863569fe7302eb4c89577d25e023097dc1de6f35a9a90f49bfb13c0519165b7",
    SCHEDULE: "c4b7b5010ed656e75b99f3e9bc1934960396d67c2c73e239517d901a7c98a102",
}
SITTINGS = (
    ("필기", "임상심리전문가 자격시험(필기) 및 정신건강임상심리사 학습평가", "2027-01-29", "금", "written"),
    ("면접", "임상심리전문가 자격시험(면접)", "2027-01-30", "토", "practical_or_oral"),
)


def _soup(path: Path) -> BeautifulSoup:
    return BeautifulSoup(path.read_text(encoding="utf-8"), "html.parser")


def verify_official_sources() -> dict:
    """Fail closed if the reviewed official snapshots or exact records change."""
    for path, expected in HASHES.items():
        actual = hashlib.sha256(path.read_bytes()).hexdigest()
        if actual != expected:
            raise ValueError(f"Reviewed source changed: {path.name}: {actual}")

    pqi = _soup(PQI)
    pairs = {}
    for tr in pqi.find_all("tr"):
        cells = tr.find_all(["th", "td"], recursive=False)
        for i in range(0, len(cells) - 1, 2):
            if cells[i].name == "th" and cells[i + 1].name == "td":
                pairs[cells[i].get_text(" ", strip=True)] = cells[i + 1].get_text(" ", strip=True)
    if (not pairs.get("자격명", "").startswith("임상심리전문가")
            or ISSUER not in pairs.get("자격발급기관", "")
            or pairs.get("등록번호") != "2013-1527"):
        raise ValueError("PQI qualification name, issuer, or registration number changed")
    if "단일등급" not in pqi.get_text(" ", strip=True):
        raise ValueError("PQI single-grade identity changed")
    annual_rows = [tr.get_text(" ", strip=True) for tr in pqi.select("#grdStatTb tr")
                   if tr.get_text(" ", strip=True).startswith("2025 ")]
    if annual_rows != ["2025 단일등급 1 370 365 124 33.97"]:
        raise ValueError("PQI 2025 annual acquisition row changed")

    license_soup = _soup(LICENSE)
    section = next(
        (dl for dl in license_soup.select("dl.agree_list")
         if dl.select_one("dt .tit") is not None
         and dl.select_one("dt .tit").get_text(" ", strip=True) == "임상심리전문가"),
        None,
    )
    if section is None:
        raise ValueError("Issuer license section missing")
    license_text = section.get_text(" ", strip=True)
    for phrase in (
        "자격증명: 임상심리전문가",
        "자격종류: 등록민간자격(제2013-1527호)",
        "기관명: (사)한국심리학회",
        "기관명: 제1분과 한국임상심리학회",
        "발급받은 총 인원수 임상심리전문가 2,081명 (2023년 2월 기준)",
    ):
        if phrase not in license_text:
            raise ValueError(f"Issuer cumulative-holder evidence changed: {phrase}")

    calendar = _soup(SCHEDULE)
    sittings = []
    for stage, exact_title, iso_date, weekday, phase in SITTINGS:
        matches = [dd for dd in calendar.find_all("dd")
                   if dd.find("strong") is not None
                   and dd.find("strong").get_text(" ", strip=True) == exact_title]
        if len(matches) != 1:
            raise ValueError(f"Expected exactly one official {stage} exam block")
        lines = [p.get_text(" ", strip=True) for p in matches[0].find_all("p", recursive=False)]
        year, month, day = map(int, iso_date.split("-"))
        if date(year, month, day).weekday() != {"금": 4, "토": 5}[weekday]:
            raise ValueError(f"Calendar weekday disagrees for {stage}")
        expected_date = f"일자 : {year}년 {month}월 {day}일({weekday})"
        if lines != [expected_date, "진행방식 : 신수중학교(광흥창역 근처)"]:
            raise ValueError(f"Official {stage} date or place changed: {lines}")
        sittings.append({
            "stage": stage, "official_title": exact_title,
            "exam_date": iso_date, "exam_date_raw": expected_date,
            "phase": phase, "location": "신수중학교(광흥창역 근처)",
        })

    return {
        "qualification_id": QID,
        "qualification_name": "임상심리전문가",
        "registration_number": "2013-1527",
        "issuer": ISSUER,
        "operating_society": "한국임상심리학회",
        "grade": "단일등급",
        "official_cumulative_unique_holders": 2081,
        "holder_count_as_of": "2023-02",
        "pqi_2025_annual_acquirers_separate": 124,
        "sittings": sittings,
        "registration_dates_published": False,
        "result_dates_published": False,
    }


def build_events(evidence: dict) -> list[dict]:
    events = []
    for index, sitting in enumerate(evidence["sittings"], start=1):
        event = empty_event(
            f"{SOURCE_ID}:{index}", SOURCE_ID, index, "임상심리전문가", sitting,
        )
        event.update(
            source_record_id=f"2013-1527:2027:{sitting['stage']}",
            source_record_url=SCHEDULE_URL,
            qualification_id=QID,
            qualification_type="등록 민간자격",
            exam_title=f"2027년 임상심리전문가 자격시험({sitting['stage']})",
            exam_kind="등록 민간자격시험",
            round_label="2027년",
            phase=sitting["phase"],
            phase_raw=sitting["stage"],
            schedule_year="2027",
            schedule_year_basis="official_operator_annual_calendar",
            exam_date_raw=sitting["exam_date_raw"],
            exam_start=sitting["exam_date"],
            exam_end=sitting["exam_date"],
            exam_location=sitting["location"],
        )
        events.append(event)
    return events


def import_events(connection: sqlite3.Connection, events: list[dict]) -> dict:
    evidence = verify_official_sources()
    if events != build_events(evidence):
        raise ValueError("Events differ from verified official calendar")
    identity = connection.execute(
        "SELECT name,family,managing_body,status,grade,registration_number "
        "FROM qualification WHERE id=?", (QID,),
    ).fetchone()
    expected = ("임상심리전문가", "private", ISSUER, "등록완료", "단일등급", "2013-1527")
    if identity != expected:
        raise ValueError(f"PQI catalog identity changed: {identity}")
    if len(events) != 2 or len({event["exam_start"] for event in events}) != 2:
        raise ValueError("Expected distinct written and interview dates")
    for event in events:
        duplicate = connection.execute(
            "SELECT id FROM exam_event WHERE qualification_id=? AND exam_start=? "
            "AND source_id<>? LIMIT 1",
            (QID, event["exam_start"], SOURCE_ID),
        ).fetchone()
        if duplicate:
            raise ValueError(f"Another source already records the same sitting: {duplicate[0]}")
    before = connection.execute("SELECT COUNT(*) FROM exam_event").fetchone()[0]
    replaced = connection.execute(
        "SELECT COUNT(*) FROM exam_event WHERE source_id=?", (SOURCE_ID,),
    ).fetchone()[0]
    existing_acquisition = connection.execute(
        "SELECT lower_bound_count,period_end_year,source_id,verdict "
        "FROM qualification_acquisition_evidence WHERE qualification_id=?", (QID,),
    ).fetchone()
    if (existing_acquisition and existing_acquisition[2] != ACQUISITION_SOURCE_ID
            and existing_acquisition[3] == "over_1000_verified"
            and (existing_acquisition[0] > 2081 or existing_acquisition[1] > 2023)):
        raise ValueError("Newer or stronger cumulative acquisition evidence already exists")
    connection.execute("PRAGMA foreign_keys=ON")
    with connection:
        upsert_source(connection, {
            "id": ACQUISITION_SOURCE_ID,
            "title": "한국심리학회 임상심리전문가 발급받은 총 인원수",
            "provider": "(사)한국심리학회",
            "source_url": LICENSE_URL,
            "raw_path": LICENSE.relative_to(ROOT).as_posix(),
            "retrieved_at_kst": datetime.now(ZoneInfo("Asia/Seoul")).isoformat(timespec="seconds"),
            "source_modified_at": None,
            "sha256": HASHES[LICENSE],
            "rows": 1,
        })
        upsert_source(connection, {
            "id": SOURCE_ID,
            "title": "한국임상심리학회 2027년도 연간 일정",
            "provider": "한국임상심리학회",
            "source_url": SCHEDULE_URL,
            "raw_path": SCHEDULE.relative_to(ROOT).as_posix(),
            "retrieved_at_kst": datetime.now(ZoneInfo("Asia/Seoul")).isoformat(timespec="seconds"),
            "source_modified_at": None,
            "sha256": HASHES[SCHEDULE],
            "rows": 2,
        })
        connection.execute(
            """INSERT INTO qualification_acquisition_evidence
            (qualification_id,lower_bound_count,period_end_year,source_id,
             source_url,source_sha256,verdict,breakdown_json)
            VALUES (?,?,?,?,?,?,?,?)
            ON CONFLICT(qualification_id) DO UPDATE SET
                lower_bound_count=excluded.lower_bound_count,
                period_end_year=excluded.period_end_year,
                source_id=excluded.source_id,
                source_url=excluded.source_url,
                source_sha256=excluded.source_sha256,
                verdict=excluded.verdict,
                breakdown_json=excluded.breakdown_json""",
            (QID, 2081, 2023, ACQUISITION_SOURCE_ID, LICENSE_URL,
             HASHES[LICENSE], "over_1000_verified",
             json.dumps({
                 "metric": "cumulative_unique_certificate_holders",
                 "official_wording": "발급받은 총 인원수",
                 "as_of": "2023-02",
                 "qualification_name": "임상심리전문가",
                 "registration_number": "2013-1527",
                 "grade": "단일등급",
                 "issuer": ISSUER,
                 "annual_2025_PQI_acquirers_separate": 124,
             }, ensure_ascii=False)),
        )
        connection.execute("DELETE FROM exam_event WHERE source_id=?", (SOURCE_ID,))
        for event in events:
            connection.execute(INSERT_EVENT, event)
        if connection.execute("PRAGMA foreign_key_check").fetchall():
            raise ValueError("Clinical-psychologist import violates foreign keys")
        after = connection.execute("SELECT COUNT(*) FROM exam_event").fetchone()[0]
        if after != before - replaced + 2:
            raise ValueError("Clinical-psychologist event count changed unexpectedly")
    return {"before": before, "after": after, "replaced": replaced}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, default=ROOT / "catalog.sqlite3")
    parser.add_argument("--import", dest="do_import", action="store_true")
    parser.add_argument("--audit-output", type=Path, default=AUDIT)
    args = parser.parse_args()
    evidence = verify_official_sources()
    events = build_events(evidence)
    outcome = None
    if args.do_import:
        with sqlite3.connect(args.database, timeout=60) as connection:
            outcome = import_events(connection, events)
    audit = {
        "checked_at_kst": datetime.now(ZoneInfo("Asia/Seoul")).isoformat(timespec="seconds"),
        "official_sources": [
            {"url": url, "path": path.relative_to(ROOT).as_posix(), "sha256": HASHES[path]}
            for path, url in ((PQI, PQI_URL), (LICENSE, LICENSE_URL), (SCHEDULE, SCHEDULE_URL))
        ],
        "evidence": evidence,
        "event_dates": [
            {"phase": event["phase"], "exam_start": event["exam_start"],
             "registration_start": event["registration_start"],
             "registration_end": event["registration_end"],
             "result_date": event["result_date"]}
            for event in events
        ],
        "no_unpublished_dates_inferred": True,
        "imported": args.do_import,
        "outcome": outcome,
    }
    args.audit_output.write_text(json.dumps(audit, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"verified": True, "qualification_id": QID,
                      "exam_dates": [e["exam_start"] for e in events],
                      "imported": args.do_import}, ensure_ascii=False))


if __name__ == "__main__":
    main()
